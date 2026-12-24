from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from string import Formatter
from typing import Literal, TypeGuard

from orbit.agent.domain.batch_file import PathFacts, check_batch, drop_repeats, is_same_entry
from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    AUTO_DONE,
    AUTO_NOTHING_LANDED,
    AUTO_PHASE_CAP,
    AUTO_PLANNED_NOTHING,
    BUSY,
    FINAL_STATUSES,
    INVALID,
    PLANNER,
    STILL_TO_RUN_STATUSES,
    UNKNOWN,
    WORK_LANE,
    ActivateSession,
    AutoEnded,
    AutoOutcome,
    BatchFinished,
    BusyChanged,
    CommandAccepted,
    CommandRefused,
    Event,
    NewSession,
    OwnershipTaken,
    PlannerDepthChanged,
    RunTasks,
    SendMessage,
    SessionStateChanged,
    SessionSummary,
    TaskMerged,
    TaskState,
    TaskStatus,
    WorkspaceEntry,
    find_session_named,
)
from orbit.protocol.batches import (
    BatchSpec,
    BatchState,
    BatchSummary,
    BatchUpdate,
    HandoffCounts,
    RepoProgress,
    RepoState,
    StageSpec,
    classify_entry,
    drop_batch,
    find_batch,
    find_batch_session,
    find_spec_problems,
    name_batch_session,
)

LOCAL_BATCHES = "A local orbit works on one repository; run orbit serve to run batches."

OWNED = "another orbit owns it"
SESSION_BUSY = "the open session is busy"
NOT_REPOSITORY = "not a git repository"
NOT_SERVED = "its workspace isn't served"
START_FAILED = "starting it failed"
DEPTH_CHANGED = "depth changed"
WORKSPACE_REMOVED = "workspace removed"
SWITCHED = "switched to another session"

RESHAPED = "Stages can only be added at the end once a repository has passed one."

STOP_FIRST = "Stop the batch first."

RESUMED = (
    "The batch was resumed; carry on: plan the next phase, or call finish_goal if the goal is done."
)

type Carry = Literal["run", "resume"]

IN_FLIGHT: frozenset[RepoState] = frozenset({"cloning", "waiting", "running"})

SETTLED_REPO_STATES: frozenset[RepoState] = frozenset({"done", "stuck", "failed"})

type HandoffOutcome = Literal["landed", "failed"]

type HubOpening = Literal["opened", "unopened"]

ENDED_UNDONE_STATUSES: frozenset[TaskStatus] = FINAL_STATUSES - {"completed"}

_OUTCOMES: Mapping[AutoOutcome, str] = {
    AUTO_PHASE_CAP: "auto reached its phase cap without a message from you",
    AUTO_NOTHING_LANDED: "a phase landed nothing",
    AUTO_PLANNED_NOTHING: "the planner planned nothing more",
}


@dataclass(frozen=True)
class RepoKey:
    batch: str
    entry: str


@dataclass(frozen=True)
class SessionPlace:
    workspace_id: str
    session: str


@dataclass(frozen=True)
class StartedBatch:
    batch: BatchSummary
    update: BatchUpdate | None = None


def check_batch_path(path: str, *, absolute: bool) -> None:
    """Raise :class:`Refused`, coded ``invalid``, unless ``path`` is ``absolute``."""
    if not absolute:
        raise Refused(INVALID, f"{path} isn't an absolute path; give the absolute path to it.")


def start_batch(
    spec: BatchSpec,
    kept: Sequence[BatchSummary],
    facts: Mapping[str, PathFacts],
    starting: Collection[str] = (),
) -> StartedBatch:
    """The batch ``spec`` starts beside the batches ``kept``, or the batch of its name among
    ``kept`` updated; the ``facts`` must cover every path ``spec`` names and those
    :func:`list_known_paths` lists.

    Raises :class:`Refused`, coded ``invalid``, when ``spec`` breaks a batch file's rules or
    changes the stages of a kept batch as :func:`update_batch` refuses.
    """
    _check_spec(spec, facts)
    batch = find_batch(kept, spec.name)
    if batch is None:
        return StartedBatch(_start_new(spec, kept, facts))
    return update_batch(batch, spec, drop_batch(kept, spec.name), facts, starting)


def _start_new(
    spec: BatchSpec, kept: Sequence[BatchSummary], facts: Mapping[str, PathFacts]
) -> BatchSummary:
    started = drop_repeats(spec, facts)
    repos = _queue_new(started.repos, _list_taken_repos(kept), facts)
    return BatchSummary(
        name=spec.name, spec=started, state=_settle_repos("running", repos), repos=repos
    )


def _queue_new(
    entries: Sequence[str], taken: Sequence[RepoKey], facts: Mapping[str, PathFacts]
) -> tuple[RepoProgress, ...]:
    return tuple(_queue(entry, _find_holder(entry, taken, facts)) for entry in entries)


def _settle_repos(state: BatchState, repos: Sequence[RepoProgress]) -> BatchState:
    return _settle(state, settled=all(repo.state in SETTLED_REPO_STATES for repo in repos))


def update_batch(
    batch: BatchSummary,
    spec: BatchSpec,
    others: Sequence[BatchSummary],
    facts: Mapping[str, PathFacts],
    starting: Collection[str],
) -> StartedBatch:
    """The ``batch`` started again as ``spec``, beside the batches ``others``; the ``facts`` must
    cover every path they name.

    Raises :class:`Refused`, coded ``invalid``, when a repository has passed a stage and ``spec``'s
    stages remove or reorder its stages rather than only add more at the end.
    """
    _check_stages(batch, spec.stages)
    updated = drop_repeats(spec, facts)
    held = _hold_repos(batch, updated, starting)
    taken = (
        *_list_taken_repos(others),
        *(RepoKey(batch=batch.name, entry=repo.repo) for repo in held),
    )
    lacking = tuple(entry for entry in updated.repos if find_repo(batch, entry) is None)
    repos = (*held, *_queue_new(lacking, taken, facts))
    entries = tuple(repo.repo for repo in repos)
    summary = batch.model_copy(
        update={
            "spec": updated.model_copy(update={"repos": entries}),
            "state": _settle_repos(batch.state, repos),
            "repos": repos,
        }
    )
    return StartedBatch(summary, _count_update(batch, held, lacking, updated, facts))


def _count_update(
    batch: BatchSummary,
    held: Sequence[RepoProgress],
    lacking: Sequence[str],
    spec: BatchSpec,
    facts: Mapping[str, PathFacts],
) -> BatchUpdate:
    return BatchUpdate(
        added=len(lacking),
        dropped=len(batch.repos) - len(held),
        kept=sum(1 for repo in held if not _is_listed(repo.repo, spec.repos, facts)),
    )


def _is_listed(entry: str, entries: Sequence[str], facts: Mapping[str, PathFacts]) -> bool:
    return any(is_same_entry(entry, other, facts) for other in entries)


def _hold_repos(
    batch: BatchSummary, spec: BatchSpec, starting: Collection[str]
) -> tuple[RepoProgress, ...]:
    return tuple(
        _reopen(repo, len(batch.spec.stages), len(spec.stages))
        for repo in batch.repos
        if repo.repo in spec.repos or _is_started(repo, starting)
    )


def _is_started(progress: RepoProgress, starting: Collection[str]) -> bool:
    return (
        progress.state != "queued" or progress.repo in starting or progress.workspace_id is not None
    )


def _check_stages(batch: BatchSummary, stages: Sequence[StageSpec]) -> None:
    if _is_passed(batch) and _is_reshaped(batch.spec.stages, stages):
        raise Refused(INVALID, RESHAPED)


def _is_passed(batch: BatchSummary) -> bool:
    return any(repo.stage > 0 or repo.state == "done" for repo in batch.repos)


def _is_reshaped(stages: Sequence[StageSpec], new: Sequence[StageSpec]) -> bool:
    titles = {stage.title for stage in stages}
    return len(new) < len(stages) or any(
        changed.title != stage.title and changed.title in titles
        for stage, changed in zip(stages, new, strict=False)
    )


def _reopen(progress: RepoProgress, stages: int, new: int) -> RepoProgress:
    if progress.state != "done" or new <= stages:
        return progress
    return progress.model_copy(
        update={"state": "queued", "reason": "", "stage": stages, "phase": 0}
    )


def list_known_paths(kept: Sequence[BatchSummary], name: str) -> tuple[str, ...]:
    batch = find_batch(kept, name)
    repos = () if batch is None else batch.repos
    own = (progress.repo for progress in repos if classify_entry(progress.repo) == "path")
    return tuple(dict.fromkeys((*list_held_paths(kept), *own)))


def list_held_paths(kept: Sequence[BatchSummary]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            taken.entry
            for taken in _list_taken_repos(kept)
            if classify_entry(taken.entry) == "path"
        )
    )


def find_finish(kept: Sequence[BatchSummary], batch: BatchSummary) -> BatchFinished | None:
    if batch.state != "finished" or _is_finished(kept, batch.name):
        return None
    states = [repo.state for repo in batch.repos]
    return BatchFinished(
        name=batch.name,
        done=states.count("done"),
        stuck=states.count("stuck"),
        failed=states.count("failed"),
    )


def _is_finished(kept: Sequence[BatchSummary], name: str) -> bool:
    batch = find_batch(kept, name)
    return batch is not None and batch.state == "finished"


def word_stage_message(stage: StageSpec) -> str:
    return f"{stage.goal}\n\nDefinition of done: {stage.done}"


def word_outcome(outcome: AutoOutcome) -> str:
    return _OUTCOMES.get(outcome, f"auto stopped: {outcome}")


def pick_starts(batch: BatchSummary, starting: Collection[str]) -> tuple[RepoProgress, ...]:
    if batch.state != "running":
        return ()
    line = sorted(_list_queued(batch, starting), key=lambda repo: repo.stage == 0)
    return tuple(line[: max(batch.spec.parallel - _count_taken(batch, starting), 0)])


def _count_taken(batch: BatchSummary, starting: Collection[str]) -> int:
    return sum(1 for repo in batch.repos if repo.state in IN_FLIGHT or repo.repo in starting)


def _list_queued(batch: BatchSummary, starting: Collection[str]) -> list[RepoProgress]:
    return [repo for repo in batch.repos if repo.state == "queued" and repo.repo not in starting]


def is_settled(batch: BatchSummary) -> bool:
    """Whether ``batch`` is finished with nothing left for its hub, so running it does nothing
    more until it's started again."""
    return batch.state == "finished" and not batch.handoff_queue and not batch.handoff_tasks


def pick_live(batches: Sequence[BatchSummary]) -> tuple[BatchSummary, ...]:
    return tuple(batch for batch in batches if not is_settled(batch))


def has_running_repo(batch: BatchSummary) -> bool:
    return any(progress.state == "running" for progress in batch.repos)


def track_running(running: frozenset[str], batch: BatchSummary) -> frozenset[str]:
    if has_running_repo(batch):
        return running | {batch.name}
    return running - {batch.name}


def find_repo(batch: BatchSummary, entry: str) -> RepoProgress | None:
    return next((repo for repo in batch.repos if repo.repo == entry), None)


def put_repo(batch: BatchSummary, progress: RepoProgress) -> BatchSummary:
    repos = tuple(progress if repo.repo == progress.repo else repo for repo in batch.repos)
    state = _settle(batch.state, settled=all(repo.state in SETTLED_REPO_STATES for repo in repos))
    return batch.model_copy(update={"repos": repos, "state": state})


def _settle(state: BatchState, *, settled: bool) -> BatchState:
    if settled and state == "running":
        return "finished"
    if not settled and state == "finished":
        return "running"
    return state


def mark_cloning(progress: RepoProgress) -> RepoProgress:
    return progress.model_copy(update={"state": "cloning", "reason": ""})


def mark_served(progress: RepoProgress, workspace_id: str, *, added: bool) -> RepoProgress:
    return progress.model_copy(
        update={"workspace_id": workspace_id, "added": progress.added or added}
    )


def mark_failed(progress: RepoProgress, reason: str) -> RepoProgress:
    return progress.model_copy(update={"state": "failed", "reason": reason})


def mark_waiting(progress: RepoProgress, reason: str) -> RepoProgress:
    return progress.model_copy(update={"state": "waiting", "reason": reason})


def mark_stuck(progress: RepoProgress, reason: str) -> RepoProgress:
    return progress.model_copy(update={"state": "stuck", "reason": reason})


def mark_running(progress: RepoProgress) -> RepoProgress:
    return progress.model_copy(update={"state": "running", "reason": ""})


def fail_start(progress: RepoProgress, reason: str) -> RepoProgress:
    moved = free_start(progress, reason)
    return progress if moved is None else moved


def free_start(progress: RepoProgress, reason: str) -> RepoProgress | None:
    words = reason or START_FAILED
    match progress.state:
        case "cloning":
            return _fail_clone(progress, words)
        case "running":
            return mark_stuck(progress, words)
        case "waiting":
            return _requeue(progress)
        case _:
            return None


def _fail_clone(progress: RepoProgress, reason: str) -> RepoProgress:
    if progress.workspace_id is None:
        return mark_failed(progress, reason)
    return _requeue(progress)


def _requeue(progress: RepoProgress) -> RepoProgress:
    return progress.model_copy(update={"state": "queued", "reason": ""})


def end_stage(
    progress: RepoProgress, outcome: AutoOutcome, phases: int, stages: int
) -> RepoProgress:
    if progress.state not in ("running", "stuck"):
        return progress
    if outcome != AUTO_DONE:
        return mark_stuck(progress, word_outcome(outcome)).model_copy(update={"phase": phases})
    if progress.stage + 1 >= stages:
        return progress.model_copy(update={"state": "done", "reason": "", "phase": phases})
    state: RepoState = "running" if progress.state == "running" else "queued"
    return progress.model_copy(
        update={"state": state, "reason": "", "stage": progress.stage + 1, "phase": 0}
    )


def pick_ended(
    batches: Sequence[BatchSummary],
    sessions: Mapping[RepoKey, str],
    workspace_id: str,
    session: str,
) -> tuple[RepoKey, ...]:
    return tuple(
        RepoKey(batch=batch.name, entry=progress.repo)
        for batch in batches
        for progress in batch.repos
        if progress.workspace_id == workspace_id
        and sessions.get(RepoKey(batch=batch.name, entry=progress.repo)) == session
    )


def is_relaunched(moved: RepoProgress) -> bool:
    return moved.state == "running"


def move_repo(
    batch: BatchSummary, entry: str, change: Callable[[RepoProgress], RepoProgress]
) -> BatchSummary:
    progress = find_repo(batch, entry)
    return batch if progress is None else put_repo(batch, change(progress))


@dataclass(frozen=True)
class Hold:
    state: Literal["waiting", "stuck"]
    reason: str


@dataclass(frozen=True)
class Open:
    session: str
    switch: ActivateSession | NewSession | None


def choose_opening(workspace: WorkspaceEntry | None, batch: str) -> Hold | Open:
    if workspace is None:
        return Hold("stuck", NOT_SERVED)
    if workspace.read_only:
        return Hold("waiting", OWNED)
    return _choose_session_opening(workspace, name_batch_session(batch))


def _choose_session_opening(workspace: WorkspaceEntry, name: str) -> Hold | Open:
    current = find_open_session(workspace)
    if current is not None and current.name == name:
        return Open(current.id, None)
    if current is None or current.state == "running":
        return Hold("waiting", SESSION_BUSY)
    return Open(current.id, _pick_switch(workspace, name))


def _pick_switch(workspace: WorkspaceEntry, name: str) -> ActivateSession | NewSession:
    saved = find_session_named(workspace, name)
    return NewSession(name=name) if saved is None else ActivateSession(session=saved.id)


def hold_repo(progress: RepoProgress, hold: Hold) -> RepoProgress:
    mark = mark_waiting if hold.state == "waiting" else mark_stuck
    return mark(progress, hold.reason)


def refuse_opening(progress: RepoProgress, code: str, reason: str) -> RepoProgress:
    if code == BUSY:
        return mark_waiting(progress, SESSION_BUSY)
    return mark_stuck(progress, reason)


def can_free_waiting(event: Event) -> bool:
    if isinstance(event, SessionStateChanged):
        return event.active and event.state == "idle"
    return isinstance(event, OwnershipTaken)


def pick_waiting(batch: BatchSummary, workspace_id: str) -> tuple[RepoProgress, ...]:
    if batch.state != "running":
        return ()
    return tuple(
        repo
        for repo in batch.repos
        if repo.state == "waiting" and repo.workspace_id == workspace_id
    )


def is_waiting(batch: BatchSummary, progress: RepoProgress) -> bool:
    workspace_id = progress.workspace_id
    return workspace_id is not None and progress in pick_waiting(batch, workspace_id)


def pick_freed(
    batch: BatchSummary, starting: Collection[str], workspace_id: str
) -> tuple[str, ...]:
    return tuple(
        repo.repo
        for repo in batch.repos
        if repo.repo in starting and repo.workspace_id in (workspace_id, None)
    )


def find_add_failure(
    answer: CommandAccepted | CommandRefused, workspace_id: str | None, facts: PathFacts
) -> str | None:
    if isinstance(answer, CommandRefused):
        return answer.message
    if workspace_id is None:
        return NOT_SERVED
    return None if facts.kind == "repository" else NOT_REPOSITORY


def find_open_session(workspace: WorkspaceEntry) -> SessionSummary | None:
    return next((session for session in workspace.sessions if session.active), None)


def find_served(workspaces: Sequence[WorkspaceEntry], path: str) -> str | None:
    return next((entry.id for entry in workspaces if entry.path == path), None)


def _check_spec(spec: BatchSpec, facts: Mapping[str, PathFacts]) -> None:
    problems = (*find_spec_problems(spec), *check_batch(spec, facts))
    errors = [problem for problem in problems if problem.severity == "error"]
    if errors:
        raise Refused(INVALID, errors[0].message)


def _list_taken_repos(kept: Sequence[BatchSummary]) -> tuple[RepoKey, ...]:
    return tuple(
        RepoKey(batch=batch.name, entry=progress.repo)
        for batch in kept
        if batch.state != "finished"
        for progress in batch.repos
    )


def _find_holder(
    entry: str, taken: Sequence[RepoKey], facts: Mapping[str, PathFacts]
) -> str | None:
    return next((other.batch for other in taken if is_same_entry(entry, other.entry, facts)), None)


def _queue(entry: str, other: str | None) -> RepoProgress:
    state: RepoState = "queued" if other is None else "failed"
    reason = "" if other is None else f"in batch {other}"
    return RepoProgress(repo=entry, workspace_id=None, stage=0, state=state, reason=reason, phase=0)


def find_batch_named(batches: Sequence[BatchSummary], name: str) -> BatchSummary:
    """The batch among ``batches`` named ``name``.

    Raises :class:`Refused`, coded ``unknown``, when there's none.
    """
    batch = find_batch(batches, name)
    if batch is None:
        raise Refused(UNKNOWN, f"No batch named {name}.")
    return batch


def stop_batch(batch: BatchSummary) -> BatchSummary:
    if batch.state != "running":
        return batch
    return batch.model_copy(update={"state": "stopped"})


def resume_batch(batch: BatchSummary, starting: Collection[str]) -> BatchSummary:
    if batch.state == "running":
        return batch
    repos = tuple(
        progress if progress.repo in starting else resume_repo(progress) for progress in batch.repos
    )
    state = _settle("running", settled=all(repo.state in SETTLED_REPO_STATES for repo in repos))
    return batch.model_copy(update={"repos": repos, "state": state})


def resume_repo(progress: RepoProgress) -> RepoProgress:
    if progress.state == "failed":
        return progress.model_copy(update={"state": "queued", "reason": ""})
    if progress.state in ("cloning", "waiting"):
        return restart_repo(progress)
    if progress.state != "stuck" or progress.reason not in (WORKSPACE_REMOVED, SWITCHED):
        return progress
    served = None if progress.reason == WORKSPACE_REMOVED else progress.workspace_id
    return progress.model_copy(update={"state": "running", "reason": "", "workspace_id": served})


def restart_batch(batch: BatchSummary) -> BatchSummary:
    if batch.state != "running":
        return batch
    return batch.model_copy(update={"repos": tuple(map(restart_repo, batch.repos))})


def restart_repo(progress: RepoProgress) -> RepoProgress:
    if progress.state not in ("cloning", "waiting"):
        return progress
    kept = progress.workspace_id if classify_entry(progress.repo) == "clone_url" else None
    return progress.model_copy(update={"state": "queued", "reason": "", "workspace_id": kept})


def pick_carried(batch: BatchSummary) -> tuple[RepoProgress, ...]:
    if batch.state != "running":
        return ()
    return tuple(progress for progress in batch.repos if progress.state == "running")


def pick_noted(batch: BatchSummary) -> tuple[RepoProgress, ...]:
    return tuple(
        progress
        for progress in batch.repos
        if progress.workspace_id is not None
        and (
            progress.state == "stuck" or (progress.state == "running" and batch.state != "running")
        )
    )


def find_batch_places(
    batches: Sequence[BatchSummary], workspaces: Sequence[WorkspaceEntry]
) -> dict[RepoKey, SessionPlace]:
    found = (
        (
            RepoKey(batch=batch.name, entry=progress.repo),
            progress.workspace_id,
            find_batch_session(workspaces, progress, batch.name),
        )
        for batch in batches
        for progress in pick_noted(batch)
    )
    return {
        key: SessionPlace(workspace_id=workspace_id, session=session.id)
        for key, workspace_id, session in found
        if workspace_id is not None and session is not None
    }


def choose_carry(carry: Carry, tasks: Sequence[TaskState]) -> RunTasks | SendMessage:
    if carry == "run" and any(task.status in STILL_TO_RUN_STATUSES for task in tasks):
        return RunTasks()
    return SendMessage(agent=PLANNER, text=RESUMED)


def check_deletable(batch: BatchSummary) -> None:
    """Raise :class:`Refused`, coded ``busy``, while ``batch`` is running."""
    if batch.state == "running":
        raise Refused(BUSY, STOP_FIRST)


def list_added(batch: BatchSummary) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            progress.workspace_id
            for progress in batch.repos
            if progress.added and progress.workspace_id is not None
        )
    )


def is_depth_lost(event: Event) -> bool:
    return isinstance(event, PlannerDepthChanged) and event.in_effect != "auto"


def mark_depth_changed(progress: RepoProgress) -> RepoProgress:
    if progress.state != "running":
        return progress
    return mark_stuck(progress, DEPTH_CHANGED)


def is_work_change(event: Event) -> TypeGuard[BusyChanged]:
    return isinstance(event, BusyChanged) and event.lane == WORK_LANE


def mark_work_changed(progress: RepoProgress, *, busy: bool) -> RepoProgress:
    """The repository as its session's work starts or ends: one stuck as auto stopped runs while
    work does, keeping its reason to be stuck for again."""
    if progress.reason in ("", DEPTH_CHANGED, WORKSPACE_REMOVED, SWITCHED):
        return progress
    if progress.state not in ("running", "stuck"):
        return progress
    return progress.model_copy(update={"state": "running" if busy else "stuck"})


def pick_lost(
    batches: Sequence[BatchSummary],
    sessions: Mapping[RepoKey, str],
    open_sessions: Mapping[str, str],
    starting: Collection[RepoKey],
) -> tuple[tuple[RepoKey, str], ...]:
    return tuple(
        (key, reason)
        for progress, key in _list_keyed_repos(batches)
        if progress.state == "running" and key not in starting
        for reason in _find_loss(progress, sessions.get(key), open_sessions)
    )


def _list_keyed_repos(batches: Sequence[BatchSummary]) -> list[tuple[RepoProgress, RepoKey]]:
    return [
        (progress, RepoKey(batch=batch.name, entry=progress.repo))
        for batch in batches
        for progress in batch.repos
    ]


def _find_loss(
    progress: RepoProgress, session: str | None, open_sessions: Mapping[str, str]
) -> tuple[str, ...]:
    if progress.workspace_id is None or session is None:
        return ()
    current = open_sessions.get(progress.workspace_id)
    if current is None:
        return (WORKSPACE_REMOVED,)
    return () if current == session else (SWITCHED,)


def hold_stopped(progress: RepoProgress) -> RepoProgress:
    return progress.model_copy(update={"state": "queued", "reason": ""})


def end_repo(batch: BatchSummary, entry: str, outcome: AutoOutcome, phases: int) -> BatchSummary:
    stages = len(batch.spec.stages)

    def change(progress: RepoProgress) -> RepoProgress:
        moved = end_stage(progress, outcome, phases, stages)
        held = batch.state == "stopped" and is_relaunched(moved)
        return hold_stopped(moved) if held else moved

    return move_repo(batch, entry, change)


def fill_handoff(stage: StageSpec, values: Mapping[str, str]) -> str | None:
    if stage.handoff is None:
        return None
    filled = "".join(
        literal + (values.get(field, "") if field else "")
        for literal, field, _, _ in Formatter().parse(stage.handoff)
    )
    return filled if filled.strip() else None


def queue_stage_handoff(
    batch: BatchSummary, entry: str, ended: AutoEnded, path: str
) -> BatchSummary:
    stage = _find_ended_stage(batch, entry) if ended.outcome == AUTO_DONE else None
    values = {"repo": entry, "path": path, "summary": ended.summary}
    prompt = None if stage is None else fill_handoff(stage, values)
    return batch if prompt is None else queue_handoff(batch, prompt)


def _find_ended_stage(batch: BatchSummary, entry: str) -> StageSpec | None:
    progress = find_repo(batch, entry)
    if batch.spec.hub is None or progress is None or progress.state not in ("running", "stuck"):
        return None
    stages = batch.spec.stages
    return stages[progress.stage] if progress.stage < len(stages) else None


def end_handing_off(batch: BatchSummary, entry: str, ended: AutoEnded, path: str) -> BatchSummary:
    handed = queue_stage_handoff(batch, entry, ended, path)
    return end_repo(handed, entry, ended.outcome, ended.phases)


def queue_handoff(batch: BatchSummary, prompt: str) -> BatchSummary:
    queue = (*batch.handoff_queue, prompt)
    return _put_handoffs(batch, queue, batch.handoff_tasks, batch.handoffs)


def take_handoff(batch: BatchSummary, task_id: str | None) -> BatchSummary:
    tasks = batch.handoff_tasks if task_id is None else (*batch.handoff_tasks, task_id)
    return _put_handoffs(batch, batch.handoff_queue[1:], tasks, batch.handoffs)


def refuse_handoff(batch: BatchSummary) -> BatchSummary:
    counts = batch.handoffs.model_copy(update={"failed": batch.handoffs.failed + 1})
    return _put_handoffs(batch, batch.handoff_queue[1:], batch.handoff_tasks, counts)


def settle_handoffs(
    batch: BatchSummary,
    tasks: Sequence[TaskState],
    unlanded: Collection[str] | None,
    waiting: Collection[str],
) -> BatchSummary:
    return _count_ended(batch, _find_ended(tasks, batch.handoff_tasks, unlanded, waiting))


def settle_released(
    batch: BatchSummary, released: Collection[str], unlanded: Collection[str]
) -> BatchSummary:
    ended = {
        task_id: settle_merge(task_id, unlanded)
        for task_id in batch.handoff_tasks
        if task_id in released
    }
    return _count_ended(batch, ended)


def _count_ended(batch: BatchSummary, ended: Mapping[str, HandoffOutcome]) -> BatchSummary:
    if not ended:
        return batch
    counts = _count_outcomes(batch.handoffs, tuple(ended.values()))
    left = tuple(task_id for task_id in batch.handoff_tasks if task_id not in ended)
    return _put_handoffs(batch, batch.handoff_queue, left, counts)


def _count_outcomes(counts: HandoffCounts, outcomes: Sequence[HandoffOutcome]) -> HandoffCounts:
    return counts.model_copy(
        update={
            "landed": counts.landed + outcomes.count("landed"),
            "failed": counts.failed + outcomes.count("failed"),
        }
    )


def _find_ended(
    tasks: Sequence[TaskState],
    handed: Collection[str],
    unlanded: Collection[str] | None,
    waiting: Collection[str],
) -> dict[str, HandoffOutcome]:
    return {
        task.id: outcome
        for task in tasks
        if task.id in handed
        for outcome in _settle_each(task, unlanded, waiting)
    }


def _settle_each(
    task: TaskState, unlanded: Collection[str] | None, waiting: Collection[str]
) -> tuple[HandoffOutcome, ...]:
    outcome = settle_hub_task(task, unlanded, waiting)
    return () if outcome is None else (outcome,)


def settle_hub_task(
    task: TaskState, unlanded: Collection[str] | None, waiting: Collection[str]
) -> HandoffOutcome | None:
    if task.status in ENDED_UNDONE_STATUSES:
        return "failed"
    if task.status != "completed" or task.id in waiting:
        return None
    return settle_completed(task, unlanded)


def settle_completed(task: TaskState, unlanded: Collection[str] | None) -> HandoffOutcome | None:
    if task.merge is not None:
        return "landed" if task.merge == "merged" else "failed"
    if unlanded is None:
        return None
    return settle_merge(task.id, unlanded)


def settle_merge(task_id: str, unlanded: Collection[str]) -> HandoffOutcome:
    return "failed" if task_id in unlanded else "landed"


def is_unmerged(merge: TaskMerged) -> bool:
    return merge.result != "merged"


def _put_handoffs(
    batch: BatchSummary, queue: tuple[str, ...], tasks: tuple[str, ...], counts: HandoffCounts
) -> BatchSummary:
    return batch.model_copy(
        update={
            "handoff_queue": queue,
            "handoff_tasks": tasks,
            "handoffs": counts.model_copy(update={"queued": len(queue)}),
        }
    )


def is_hub_needed(batch: BatchSummary, opening: HubOpening) -> bool:
    if batch.spec.hub is None or batch.state == "stopped":
        return False
    unopened = opening == "unopened" and (batch.state == "running" or bool(batch.handoff_tasks))
    return bool(batch.handoff_queue) or unopened
