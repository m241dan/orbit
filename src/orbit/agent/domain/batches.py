"""The rules of the batches the server keeps: what starting one keeps, how starting one kept
already updates it, when it's refused, where a batch kept again goes among the others, and how a
running batch moves on: which repositories start next, where each stands after what's heard of
it, when the batch is finished, and the words its stages and reasons are given in; and how a
batch is stopped, resumed, deleted and carried on after a restart."""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from string import Formatter
from typing import Literal

from orbit.agent.domain.batch_file import PathFacts, check_batch, drop_repeats, is_same_entry
from orbit.agent.domain.board import CUT_SHORT
from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    AUTO_DONE,
    AUTO_NOTHING_LANDED,
    AUTO_PHASE_CAP,
    AUTO_PLANNED_NOTHING,
    BUSY,
    INVALID,
    PLANNER,
    UNKNOWN,
    UNSETTLED_STATUSES,
    ActivateSession,
    AutoEnded,
    AutoOutcome,
    BatchFinished,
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
    find_spec_problems,
    name_batch_session,
)

LOCAL_BATCHES = "A local orbit works on one repository; run orbit serve to run batches."
"""The refusal a local orbit gives a batch."""

OWNED = "another orbit owns it"
SESSION_BUSY = "the open session is busy"
NOT_REPOSITORY = "not a git repository"
NOT_SERVED = "its workspace isn't served"
START_FAILED = "starting it failed"
DEPTH_CHANGED = "depth changed"
WORKSPACE_REMOVED = "workspace removed"
SWITCHED = "switched to another session"
"""The reasons a repository waits, or fails or is stuck, that the runner finds itself."""

RESHAPED = "Stages can only be added at the end once a repository has passed one."
"""The refusal for a batch started again that removes or reorders its stages."""

STOP_FIRST = "Stop the batch first."
"""The refusal for deleting a running batch."""

RESUMED = (
    "The batch was resumed; carry on: plan the next phase, or call finish_goal if the goal is done."
)
"""The message a running repository's planner gets as its batch is resumed, or as it carries on
after a restart with nothing to run."""

type Carry = Literal["run", "resume"]
"""The way a running repository's batch session carries on: ``run`` starts its run, as after a
restart, and ``resume`` tells its planner the batch was resumed."""

IN_FLIGHT: frozenset[RepoState] = frozenset({"cloning", "waiting", "running"})
"""The repository states that take one of a batch's ``parallel`` places."""

SETTLED: frozenset[RepoState] = frozenset({"done", "stuck", "failed"})
"""The repository states a batch is finished with, once every repository is in one."""

type HandoffOutcome = Literal["landed", "failed"]
"""The end of a task handed off to a batch's hub: its work ``landed``, or it ``failed``."""

type HubOpening = Literal["opened", "unopened"]
"""Whether a batch's hub session has been opened since the runner started, or not."""

_FAILED: frozenset[TaskStatus] = frozenset({"gave_up", "unverified", "error", "cancelled"})
"""The statuses of a task that ended without its work done."""

_OUTCOMES: Mapping[AutoOutcome, str] = {
    AUTO_PHASE_CAP: "auto reached its phase cap without a message from you",
    AUTO_NOTHING_LANDED: "a phase landed nothing",
    AUTO_PLANNED_NOTHING: "the planner planned nothing more",
}
"""The words for each way auto stops short of a stage's goal."""


@dataclass(frozen=True)
class RepoKey:
    """A repository of a batch: the ``batch``'s name and the repository's ``entry``."""

    batch: str
    entry: str


@dataclass(frozen=True)
class SessionPlace:
    """The place of a session: its workspace's ``workspace_id`` and the ``session``'s id."""

    workspace_id: str
    session: str


@dataclass(frozen=True)
class StartedBatch:
    """The ``batch`` a start keeps and, if it updated the batch of its name, the ``update``
    counting what that did."""

    batch: BatchSummary
    update: BatchUpdate | None = None


def check_batch_path(path: str, *, absolute: bool) -> None:
    """Refuse a batch naming the repository or hub at ``path`` as ``invalid`` unless it's
    ``absolute``."""
    if not absolute:
        raise Refused(INVALID, f"{path} isn't an absolute path; give the absolute path to it.")


def start_batch(
    spec: BatchSpec,
    kept: Sequence[BatchSummary],
    facts: Mapping[str, PathFacts],
    starting: Collection[str] = (),
) -> StartedBatch:
    """The batch ``spec`` starts beside the batches ``kept``, or the batch of its name among
    ``kept`` updated.

    A new batch runs with each repository queued at its first stage. A repository that an unfinished
    batch among ``kept`` already lists, as the same entry or the same repository by
    :func:`is_same_entry`, fails ``in batch <name>``, naming the earliest such batch; when every
    repository fails, the batch is finished at once. An entry that repeats an earlier one is
    dropped, from the batch's spec too, as :func:`drop_repeats` drops it. A batch among ``kept``
    with ``spec``'s name is updated instead, by :func:`update_batch`, with the repositories whose
    entries are ``starting`` taken as started. The ``facts`` cover every path ``spec`` names, and
    the paths :func:`list_known_paths` lists of ``kept``.

    Raises :class:`Refused`, coded ``invalid`` with the first error's message, when ``spec`` breaks
    a batch file's rules, alone or given the ``facts`` of its paths, or changes the stages of a kept
    batch as :func:`update_batch` refuses.
    """
    _check_spec(spec, facts)
    batch = next((each for each in kept if each.name == spec.name), None)
    if batch is None:
        return StartedBatch(_start_new(spec, kept, facts))
    others = tuple(each for each in kept if each.name != spec.name)
    return update_batch(batch, spec, others, facts, starting)


def _start_new(
    spec: BatchSpec, kept: Sequence[BatchSummary], facts: Mapping[str, PathFacts]
) -> BatchSummary:
    """The new batch ``spec`` starts, with a name none of ``kept`` has, as :func:`start_batch`
    says."""
    started = drop_repeats(spec, facts)
    repos = _queue_new(started.repos, _list_taken_repos(kept), facts)
    return BatchSummary(
        name=spec.name, spec=started, state=_settle_repos("running", repos), repos=repos
    )


def _queue_new(
    entries: Sequence[str], taken: Sequence[RepoKey], facts: Mapping[str, PathFacts]
) -> tuple[RepoProgress, ...]:
    """The repositories ``entries`` as they join a batch: each queued at its first stage, or failed
    if one of the ``taken`` entries already has it, as :func:`_find_holder` tells."""
    return tuple(_queue(entry, _find_holder(entry, taken, facts)) for entry in entries)


def _settle_repos(state: BatchState, repos: Sequence[RepoProgress]) -> BatchState:
    """The state of a batch in ``state`` with ``repos``, as :func:`_settle` settles it."""
    return _settle(state, settled=all(repo.state in SETTLED for repo in repos))


def update_batch(
    batch: BatchSummary,
    spec: BatchSpec,
    others: Sequence[BatchSummary],
    facts: Mapping[str, PathFacts],
    starting: Collection[str],
) -> StartedBatch:
    """The ``batch`` started again as ``spec``, which has its name, beside the batches ``others``.

    Its repositories stay in their order, except those ``spec`` doesn't list that are queued, not
    ``starting`` and hold no workspace, which are dropped. The entries ``spec`` lists that it lacks
    are appended, each queued at its first stage, or failed ``in batch <name>`` when another
    unfinished batch, or this one, lists it already. It takes ``spec``'s ``parallel``, ``hub`` and
    stages: each repository gets the new text at the stages it hasn't started, and one done goes
    back to queued at the first stage added. A stopped batch stays stopped; any other is finished or
    running again as :func:`put_repo` settles it. Its spec's repositories are those it holds, and
    its handoffs stay as they were. The ``facts`` cover every path ``batch``, ``spec`` and
    ``others`` name.

    The update counts the entries appended, the repositories dropped, and those kept though ``spec``
    lists them under no entry, as :func:`is_same_entry` tells.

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
    """The counts of what updating ``batch`` to ``spec`` did, holding the repositories ``held`` and
    appending the entries ``lacking``, given the ``facts`` of every path they name."""
    return BatchUpdate(
        added=len(lacking),
        dropped=len(batch.repos) - len(held),
        kept=sum(1 for repo in held if not _is_listed(repo.repo, spec.repos, facts)),
    )


def _is_listed(entry: str, entries: Sequence[str], facts: Mapping[str, PathFacts]) -> bool:
    """Whether one of ``entries`` is the repository ``entry``, as :func:`is_same_entry` tells,
    given the ``facts`` of every path among them."""
    return any(is_same_entry(entry, other, facts) for other in entries)


def _hold_repos(
    batch: BatchSummary, spec: BatchSpec, starting: Collection[str]
) -> tuple[RepoProgress, ...]:
    """The repositories ``batch`` keeps as it's updated to ``spec``: those ``spec`` lists, or
    started, as :func:`_is_started` tells, each as :func:`_reopen` makes it."""
    return tuple(
        _reopen(repo, len(batch.spec.stages), len(spec.stages))
        for repo in batch.repos
        if repo.repo in spec.repos or _is_started(repo, starting)
    )


def _is_started(progress: RepoProgress, starting: Collection[str]) -> bool:
    """Whether the repository of ``progress`` has started: it's past ``queued``, its entry is
    ``starting``, or it holds a workspace, as one queued again keeping its served workspace does."""
    return (
        progress.state != "queued" or progress.repo in starting or progress.workspace_id is not None
    )


def _check_stages(batch: BatchSummary, stages: Sequence[StageSpec]) -> None:
    """Refuse ``stages`` for ``batch`` as :func:`update_batch` says."""
    if _is_passed(batch) and _is_reshaped(batch.spec.stages, stages):
        raise Refused(INVALID, RESHAPED)


def _is_passed(batch: BatchSummary) -> bool:
    """Whether one of ``batch``'s repositories has passed a stage: it's at a later one, or
    done."""
    return any(repo.stage > 0 or repo.state == "done" for repo in batch.repos)


def _is_reshaped(stages: Sequence[StageSpec], new: Sequence[StageSpec]) -> bool:
    """Whether the ``new`` stages do more to ``stages`` than change their text and add more at
    the end: they're fewer, or one of the first of them has the title of another of
    ``stages``, moved there."""
    titles = {stage.title for stage in stages}
    return len(new) < len(stages) or any(
        changed.title != stage.title and changed.title in titles
        for stage, changed in zip(stages, new, strict=False)
    )


def _reopen(progress: RepoProgress, stages: int, new: int) -> RepoProgress:
    """The ``progress`` of a repository in a batch whose ``stages`` stages are now ``new``: queued
    again at the first stage added if it was done and stages were added, else as it is."""
    if progress.state != "done" or new <= stages:
        return progress
    return progress.model_copy(
        update={"state": "queued", "reason": "", "stage": stages, "phase": 0}
    )


def list_known_paths(kept: Sequence[BatchSummary], name: str) -> tuple[str, ...]:
    """The paths beside a spec's own that :func:`start_batch` needs facts of to start the batch
    ``name`` beside ``kept``: those :func:`list_held_paths` lists, then the path entries of the
    batch ``name`` among ``kept``, if any, which it may update, each once."""
    own = (
        progress.repo
        for batch in kept
        if batch.name == name
        for progress in batch.repos
        if classify_entry(progress.repo) == "path"
    )
    return tuple(dict.fromkeys((*list_held_paths(kept), *own)))


def list_held_paths(kept: Sequence[BatchSummary]) -> tuple[str, ...]:
    """The entries of the batches among ``kept`` not finished that are paths, whose facts
    :func:`start_batch` needs to tell a repository they hold reached by another path."""
    return tuple(
        dict.fromkeys(
            taken.entry
            for taken in _list_taken_repos(kept)
            if classify_entry(taken.entry) == "path"
        )
    )


def find_finish(kept: Sequence[BatchSummary], batch: BatchSummary) -> BatchFinished | None:
    """The news that ``batch`` finished, if keeping it in place of the batch of its name among
    ``kept`` makes it ``finished``; none if it isn't, or the kept one already was.

    The news counts its repositories ``done``, ``stuck`` and ``failed``.
    """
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
    """Whether the batch ``name`` among ``kept`` is ``finished``; not if there's none."""
    return any(other.name == name and other.state == "finished" for other in kept)


def word_stage_message(stage: StageSpec) -> str:
    """The message the planner of a repository's batch session is given for ``stage``: its goal,
    then its definition of done."""
    return f"{stage.goal}\n\nDefinition of done: {stage.done}"


def word_outcome(outcome: AutoOutcome) -> str:
    """The words for why a repository is stuck after auto ended a stage with ``outcome``."""
    return _OUTCOMES.get(outcome, f"auto stopped: {outcome}")


def pick_starts(batch: BatchSummary, starting: Collection[str]) -> tuple[RepoProgress, ...]:
    """The queued repositories of ``batch`` to start now, besides those whose entries are
    ``starting`` already; none unless it's running.

    They fill the ``parallel`` places left free by those in flight or starting. Those picked up
    again after being stuck, queued past their first stage, go first, then the rest, each in list
    order.
    """
    if batch.state != "running":
        return ()
    line = sorted(_list_queued(batch, starting), key=lambda repo: repo.stage == 0)
    return tuple(line[: max(batch.spec.parallel - _count_taken(batch, starting), 0)])


def _count_taken(batch: BatchSummary, starting: Collection[str]) -> int:
    """The number of ``batch``'s places taken by its repositories in flight or whose entries are
    ``starting``."""
    return sum(1 for repo in batch.repos if repo.state in IN_FLIGHT or repo.repo in starting)


def _list_queued(batch: BatchSummary, starting: Collection[str]) -> list[RepoProgress]:
    """The queued repositories of ``batch`` but those whose entries are ``starting``, in list
    order."""
    return [repo for repo in batch.repos if repo.state == "queued" and repo.repo not in starting]


def find_repo(batch: BatchSummary, entry: str) -> RepoProgress | None:
    """The progress of ``batch`` in the repository ``entry``, if it lists it."""
    return next((repo for repo in batch.repos if repo.repo == entry), None)


def put_repo(batch: BatchSummary, progress: RepoProgress) -> BatchSummary:
    """The ``batch`` with ``progress`` in place of its repository's progress.

    The batch finishes once every repository is settled while it ran, and runs again once one is no
    longer settled after it finished.
    """
    repos = tuple(progress if repo.repo == progress.repo else repo for repo in batch.repos)
    state = _settle(batch.state, settled=all(repo.state in SETTLED for repo in repos))
    return batch.model_copy(update={"repos": repos, "state": state})


def _settle(state: BatchState, *, settled: bool) -> BatchState:
    """The state of a batch in ``state`` once its repositories are all ``settled``, or not."""
    if settled and state == "running":
        return "finished"
    if not settled and state == "finished":
        return "running"
    return state


def mark_cloning(progress: RepoProgress) -> RepoProgress:
    """The ``progress`` of a repository whose URL is being cloned."""
    return progress.model_copy(update={"state": "cloning", "reason": ""})


def mark_served(progress: RepoProgress, workspace_id: str, *, added: bool) -> RepoProgress:
    """The ``progress`` of a repository once served as ``workspace_id``, noting whether the batch
    ``added`` it, now or before."""
    return progress.model_copy(
        update={"workspace_id": workspace_id, "added": progress.added or added}
    )


def mark_failed(progress: RepoProgress, reason: str) -> RepoProgress:
    """The ``progress`` of a repository that can't run, for ``reason``."""
    return progress.model_copy(update={"state": "failed", "reason": reason})


def mark_waiting(progress: RepoProgress, reason: str) -> RepoProgress:
    """The ``progress`` of a repository waiting, for ``reason``, to open its batch session."""
    return progress.model_copy(update={"state": "waiting", "reason": reason})


def mark_stuck(progress: RepoProgress, reason: str) -> RepoProgress:
    """The ``progress`` of a repository whose stage stopped short of its goal, for ``reason``."""
    return progress.model_copy(update={"state": "stuck", "reason": reason})


def mark_running(progress: RepoProgress) -> RepoProgress:
    """The ``progress`` of a repository whose planner has been given its stage."""
    return progress.model_copy(update={"state": "running", "reason": ""})


def fail_start(progress: RepoProgress, reason: str) -> RepoProgress:
    """The ``progress`` of a repository whose start failed partway, for ``reason``, moved as
    :func:`free_start` moves it; unchanged in any state not in flight."""
    moved = free_start(progress, reason)
    return progress if moved is None else moved


def free_start(progress: RepoProgress, reason: str) -> RepoProgress | None:
    """The ``progress`` of a repository whose start failed partway, moved to free the place it took;
    none in any state not in flight, which takes no place to free.

    Its reason is ``reason``, or :data:`START_FAILED` when that's blank. A clone not yet served
    fails; a running stage is stuck, as its planner may not have it; a waiting repository, or a
    cloned one served already, is queued again, to start from its workspace.
    """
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
    """The cloning ``progress`` once its start failed partway, for ``reason``: failed while its
    clone isn't served, else queued again, to start from its workspace."""
    if progress.workspace_id is None:
        return mark_failed(progress, reason)
    return _requeue(progress)


def _requeue(progress: RepoProgress) -> RepoProgress:
    """The ``progress`` queued again, its reason cleared."""
    return progress.model_copy(update={"state": "queued", "reason": ""})


def end_stage(
    progress: RepoProgress, outcome: AutoOutcome, phases: int, stages: int
) -> RepoProgress:
    """The ``progress`` once auto ended its stage's goal with ``outcome`` after ``phases`` phases,
    in a batch of ``stages`` stages.

    Running, ``done`` runs the next stage, from its first phase, or makes it done after the last,
    and any other outcome makes it stuck, saying why. Stuck, ``done`` queues it at the next stage,
    or makes it done after the last. In any other state, nothing changes.
    """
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
    """The repositories among ``batches`` that auto ending the goal of the session ``session`` of
    the workspace ``workspace_id`` moves on: those served there whose batch session, by
    ``sessions``, is that one."""
    return tuple(
        RepoKey(batch=batch.name, entry=progress.repo)
        for batch in batches
        for progress in batch.repos
        if progress.workspace_id == workspace_id
        and sessions.get(RepoKey(batch=batch.name, entry=progress.repo)) == session
    )


def is_relaunched(moved: RepoProgress) -> bool:
    """Whether the repository of ``moved``, once an auto ending moved it on, starts its next stage:
    it's still running."""
    return moved.state == "running"


def move_repo(
    batch: BatchSummary, entry: str, change: Callable[[RepoProgress], RepoProgress]
) -> BatchSummary:
    """The ``batch`` with the repository ``entry`` as ``change`` makes it, put as :func:`put_repo`
    puts it; unchanged if it doesn't list ``entry``."""
    progress = find_repo(batch, entry)
    return batch if progress is None else put_repo(batch, change(progress))


@dataclass(frozen=True)
class Hold:
    """A repository can't open its batch session now: it goes to ``state`` for ``reason``."""

    state: Literal["waiting", "stuck"]
    reason: str


@dataclass(frozen=True)
class Open:
    """A repository opens its batch session: attached to the workspace's open ``session``, it
    sends ``switch``, if any, to make its batch session the open one."""

    session: str
    switch: ActivateSession | NewSession | None


def choose_opening(workspace: WorkspaceEntry | None, batch: str) -> Hold | Open:
    """The way a repository of the batch ``batch``, served as ``workspace``, opens its batch
    session, or the hold that keeps it from opening it.

    It's stuck once ``workspace`` is none, as it isn't served, and waits while another orbit owns
    the workspace, or while the workspace's open session, another one, runs work. Its batch session,
    if open already, is attached to; else the saved one is activated, or a new one made.
    """
    if workspace is None:
        return Hold("stuck", NOT_SERVED)
    if workspace.read_only:
        return Hold("waiting", OWNED)
    return _choose_session_opening(workspace, name_batch_session(batch))


def _choose_session_opening(workspace: WorkspaceEntry, name: str) -> Hold | Open:
    """The way the session ``name`` is opened in ``workspace``, as :func:`choose_opening` says, once
    no other orbit owns it."""
    current = find_open_session(workspace)
    if current is not None and current.name == name:
        return Open(current.id, None)
    if current is None or current.state == "running":
        return Hold("waiting", SESSION_BUSY)
    return Open(current.id, _pick_switch(workspace, name))


def _pick_switch(workspace: WorkspaceEntry, name: str) -> ActivateSession | NewSession:
    """The command that makes the session ``name`` the open one in ``workspace``: activating the
    saved one, if there is one, else making it."""
    saved = next((session for session in workspace.sessions if session.name == name), None)
    return NewSession(name=name) if saved is None else ActivateSession(session=saved.id)


def hold_repo(progress: RepoProgress, hold: Hold) -> RepoProgress:
    """The ``progress`` held as ``hold`` says, waiting or stuck for its reason."""
    mark = mark_waiting if hold.state == "waiting" else mark_stuck
    return mark(progress, hold.reason)


def refuse_opening(progress: RepoProgress, code: str, reason: str) -> RepoProgress:
    """The ``progress`` once the host refused, coded ``code``, to open its batch session, saying
    ``reason``: waiting while the open session is busy, else stuck for that reason."""
    if code == BUSY:
        return mark_waiting(progress, SESSION_BUSY)
    return mark_stuck(progress, reason)


def can_free_waiting(event: Event) -> bool:
    """Whether ``event``, published in a workspace, may let a repository waiting there open its
    batch session, releasing the holds :func:`choose_opening` and :func:`refuse_opening` put
    it in: the open session went idle, or this orbit took the repository over."""
    if isinstance(event, SessionStateChanged):
        return event.active and event.state == "idle"
    return isinstance(event, OwnershipTaken)


def pick_waiting(batch: BatchSummary, workspace_id: str) -> tuple[RepoProgress, ...]:
    """The repositories of ``batch`` waiting in the workspace ``workspace_id``, to start again once
    something there :func:`can_free_waiting`; none unless it's running."""
    if batch.state != "running":
        return ()
    return tuple(
        repo
        for repo in batch.repos
        if repo.state == "waiting" and repo.workspace_id == workspace_id
    )


def is_waiting(batch: BatchSummary, progress: RepoProgress) -> bool:
    """Whether the repository of ``progress`` waits in ``batch``, to start again once its workspace
    is freed, as :func:`pick_waiting` says."""
    workspace_id = progress.workspace_id
    return workspace_id is not None and progress in pick_waiting(batch, workspace_id)


def pick_freed(
    batch: BatchSummary, starting: Collection[str], workspace_id: str
) -> tuple[str, ...]:
    """The entries among ``starting`` of ``batch``'s repositories that freeing the workspace
    ``workspace_id`` may affect: those served there, or not served yet.

    One not served yet may yet be added as that workspace, may have found it busy from what it read
    before it was freed, and so be left waiting once its start ends.
    """
    return tuple(
        repo.repo
        for repo in batch.repos
        if repo.repo in starting and repo.workspace_id in (workspace_id, None)
    )


def find_add_failure(
    answer: CommandAccepted | CommandRefused, workspace_id: str | None, facts: PathFacts
) -> str | None:
    """The reason a repository fails once ``AddWorkspace`` answered its path with ``answer``, if it
    does.

    It fails with the refusal's message, as its workspace isn't served when ``workspace_id`` is
    none, or as it isn't a git repository by the ``facts`` of its path.
    """
    if isinstance(answer, CommandRefused):
        return answer.message
    if workspace_id is None:
        return NOT_SERVED
    return None if facts.kind == "repository" else NOT_REPOSITORY


def find_open_session(workspace: WorkspaceEntry) -> SessionSummary | None:
    """The open session of ``workspace``, if the catalog marks one."""
    return next((session for session in workspace.sessions if session.active), None)


def find_workspace(
    workspaces: Sequence[WorkspaceEntry], workspace_id: str
) -> WorkspaceEntry | None:
    """The workspace among ``workspaces`` whose id is ``workspace_id``, if any."""
    return next((entry for entry in workspaces if entry.id == workspace_id), None)


def find_served(workspaces: Sequence[WorkspaceEntry], path: str) -> str | None:
    """The id of the workspace among ``workspaces`` served at ``path``, if any."""
    return next((entry.id for entry in workspaces if entry.path == path), None)


def _check_spec(spec: BatchSpec, facts: Mapping[str, PathFacts]) -> None:
    """Refuse ``spec`` as :func:`start_batch` says, if it breaks a rule, given the ``facts`` of
    its paths."""
    problems = (*find_spec_problems(spec), *check_batch(spec, facts))
    errors = [problem for problem in problems if problem.severity == "error"]
    if errors:
        raise Refused(INVALID, errors[0].message)


def _list_taken_repos(kept: Sequence[BatchSummary]) -> tuple[RepoKey, ...]:
    """The repositories of the unfinished batches among ``kept``, each keyed by its entry and the
    name of the batch that lists it, in the order they're kept."""
    return tuple(
        RepoKey(batch=batch.name, entry=progress.repo)
        for batch in kept
        if batch.state != "finished"
        for progress in batch.repos
    )


def _find_holder(
    entry: str, taken: Sequence[RepoKey], facts: Mapping[str, PathFacts]
) -> str | None:
    """The name of the first batch among the ``taken`` repositories that has ``entry``, as
    :func:`is_same_entry` tells, if any."""
    return next((other.batch for other in taken if is_same_entry(entry, other.entry, facts)), None)


def _queue(entry: str, other: str | None) -> RepoProgress:
    """The repository ``entry`` of a batch just started: queued at its first stage, or failed
    if the batch ``other`` has it already."""
    state: RepoState = "queued" if other is None else "failed"
    reason = "" if other is None else f"in batch {other}"
    return RepoProgress(repo=entry, workspace_id=None, stage=0, state=state, reason=reason, phase=0)


def find_batch_named(batches: Sequence[BatchSummary], name: str) -> BatchSummary:
    """The batch among ``batches`` named ``name``.

    Raises :class:`Refused`, coded ``unknown``, when there's none.
    """
    batch = next((batch for batch in batches if batch.name == name), None)
    if batch is None:
        raise Refused(UNKNOWN, f"No batch named {name}.")
    return batch


def stop_batch(batch: BatchSummary) -> BatchSummary:
    """The ``batch`` once stopped: a running one ``stopped``, any other as it is."""
    if batch.state != "running":
        return batch
    return batch.model_copy(update={"state": "stopped"})


def resume_batch(batch: BatchSummary, starting: Collection[str]) -> BatchSummary:
    """The ``batch`` once resumed: a running one as it is, any other running again, or finished once
    every repository is settled.

    Each repository is resumed as :func:`resume_repo` says, but those whose entries are ``starting``
    already, which their starts move on.
    """
    if batch.state == "running":
        return batch
    repos = tuple(
        progress if progress.repo in starting else resume_repo(progress) for progress in batch.repos
    )
    state = _settle("running", settled=all(repo.state in SETTLED for repo in repos))
    return batch.model_copy(update={"repos": repos, "state": state})


def resume_repo(progress: RepoProgress) -> RepoProgress:
    """The ``progress`` of a repository as its batch is resumed.

    A failed one is queued again at its stage. One cloning or waiting is queued again as
    :func:`restart_repo` says, as nothing else starts it again. One stuck as its workspace was
    removed runs again, to be served anew; one stuck as another session was activated runs again, to
    reopen its batch session. Any other is as it is.
    """
    if progress.state == "failed":
        return progress.model_copy(update={"state": "queued", "reason": ""})
    if progress.state in ("cloning", "waiting"):
        return restart_repo(progress)
    if progress.state != "stuck" or progress.reason not in (WORKSPACE_REMOVED, SWITCHED):
        return progress
    served = None if progress.reason == WORKSPACE_REMOVED else progress.workspace_id
    return progress.model_copy(update={"state": "running", "reason": "", "workspace_id": served})


def restart_batch(batch: BatchSummary) -> BatchSummary:
    """The ``batch`` as the server starts again: running, with each repository cloning or waiting
    queued again as :func:`restart_repo` says; stopped or finished, as it is."""
    if batch.state != "running":
        return batch
    return batch.model_copy(update={"repos": tuple(map(restart_repo, batch.repos))})


def restart_repo(progress: RepoProgress) -> RepoProgress:
    """The ``progress`` of a repository as the server starts again: cloning or waiting, queued
    again, to start over from adding its workspace; in any other state, as it is.

    A URL's clone keeps its workspace, so it isn't cloned again.
    """
    if progress.state not in ("cloning", "waiting"):
        return progress
    kept = progress.workspace_id if classify_entry(progress.repo) == "clone_url" else None
    return progress.model_copy(update={"state": "queued", "reason": "", "workspace_id": kept})


def pick_carried(batch: BatchSummary) -> tuple[RepoProgress, ...]:
    """The running repositories of ``batch``, whose batch sessions carry on as it's resumed or the
    server starts again; none unless it's running."""
    if batch.state != "running":
        return ()
    return tuple(progress for progress in batch.repos if progress.state == "running")


def pick_noted(batch: BatchSummary) -> tuple[RepoProgress, ...]:
    """The served repositories of ``batch`` that an auto ending in their batch session still moves
    on, though they don't carry on, as the server starts again: stuck ones, and running ones unless
    the batch is running."""
    return tuple(
        progress
        for progress in batch.repos
        if progress.workspace_id is not None
        and (
            progress.state == "stuck" or (progress.state == "running" and batch.state != "running")
        )
    )


def find_batch_sessions(
    batches: Sequence[BatchSummary], workspaces: Sequence[WorkspaceEntry]
) -> dict[RepoKey, str]:
    """The id of the batch session of each repository among ``batches`` that :func:`pick_noted`
    picks, by its key, when its workspace among ``workspaces`` keeps a session of that name."""
    found = (
        (
            RepoKey(batch=batch.name, entry=progress.repo),
            _find_session_named(workspaces, progress, batch.name),
        )
        for batch in batches
        for progress in pick_noted(batch)
    )
    return {key: session for key, session in found if session is not None}


def _find_session_named(
    workspaces: Sequence[WorkspaceEntry], progress: RepoProgress, batch: str
) -> str | None:
    """The id of the session the batch ``batch`` runs in, in the workspace among ``workspaces`` that
    serves the repository of ``progress``, if it keeps one."""
    workspace = next((entry for entry in workspaces if entry.id == progress.workspace_id), None)
    name = name_batch_session(batch)
    sessions = () if workspace is None else workspace.sessions
    return next((session.id for session in sessions if session.name == name), None)


def choose_carry(carry: Carry, tasks: Sequence[TaskState]) -> RunTasks | SendMessage:
    """The command a running repository's batch session, holding ``tasks``, is sent to carry on as
    ``carry`` says.

    With ``run``, its run is started if a task is still to run; otherwise, and always with
    ``resume``, its planner is told the batch was resumed.
    """
    if carry == "run" and any(_is_to_run(task) for task in tasks):
        return RunTasks()
    return SendMessage(agent=PLANNER, text=RESUMED)


def _is_to_run(task: TaskState) -> bool:
    """Whether ``task`` is one a run would run: unsettled, or cut short."""
    return task.status in UNSETTLED_STATUSES or task.status in CUT_SHORT


def check_deletable(batch: BatchSummary) -> None:
    """Refuse deleting ``batch`` as ``busy`` while it's running."""
    if batch.state == "running":
        raise Refused(BUSY, STOP_FIRST)


def list_added(batch: BatchSummary) -> tuple[str, ...]:
    """The ids of the workspaces ``batch`` added, each once, which deleting it stops serving."""
    return tuple(
        dict.fromkeys(
            progress.workspace_id
            for progress in batch.repos
            if progress.added and progress.workspace_id is not None
        )
    )


def is_depth_lost(event: Event) -> bool:
    """Whether ``event``, published in a batch session, takes it off the ``auto`` depth."""
    return isinstance(event, PlannerDepthChanged) and event.in_effect != "auto"


def mark_depth_changed(progress: RepoProgress) -> RepoProgress:
    """The ``progress`` once its batch session's planner left the ``auto`` depth: stuck saying so if
    it was running, else as it is."""
    if progress.state != "running":
        return progress
    return mark_stuck(progress, DEPTH_CHANGED)


def pick_lost(
    batches: Sequence[BatchSummary],
    sessions: Mapping[RepoKey, str],
    open_sessions: Mapping[str, str],
    starting: Collection[RepoKey],
) -> tuple[tuple[RepoKey, str], ...]:
    """The running repositories among ``batches`` whose batch session, by ``sessions``, is no longer
    the open one of their workspace, each with the reason it's stuck.

    The reason is that their workspace is no longer among those ``open_sessions`` lists the open
    session of, or that another session is open there. Those not served yet, whose batch session
    isn't known, and those ``starting``, which open it themselves, are left out.
    """
    return tuple(
        (key, reason)
        for progress, key in _list_keyed_repos(batches)
        if progress.state == "running" and key not in starting
        for reason in _find_loss(progress, sessions.get(key), open_sessions)
    )


def _list_keyed_repos(batches: Sequence[BatchSummary]) -> list[tuple[RepoProgress, RepoKey]]:
    """The progress of each repository among ``batches``, with its key."""
    return [
        (progress, RepoKey(batch=batch.name, entry=progress.repo))
        for batch in batches
        for progress in batch.repos
    ]


def _find_loss(
    progress: RepoProgress, session: str | None, open_sessions: Mapping[str, str]
) -> tuple[str, ...]:
    """The reason the repository of ``progress`` lost its batch session ``session``, by the
    ``open_sessions`` of the workspaces served: none, or one reason.

    There's none too while the repository isn't served or ``session`` isn't known.
    """
    if progress.workspace_id is None or session is None:
        return ()
    current = open_sessions.get(progress.workspace_id)
    if current is None:
        return (WORKSPACE_REMOVED,)
    return () if current == session else (SWITCHED,)


def hold_stopped(progress: RepoProgress) -> RepoProgress:
    """The ``progress`` of a repository whose batch stopped while its start was under way, before
    its batch session was given a stage: queued again, keeping its workspace."""
    return progress.model_copy(update={"state": "queued", "reason": ""})


def end_repo(batch: BatchSummary, entry: str, outcome: AutoOutcome, phases: int) -> BatchSummary:
    """The ``batch`` once auto ended the stage of its repository ``entry`` with ``outcome`` after
    ``phases`` phases, as :func:`end_stage` says.

    While ``batch`` is stopped, a repository moving on to its next stage is queued at it instead, so
    no stage is sent until it's resumed.
    """
    stages = len(batch.spec.stages)

    def change(progress: RepoProgress) -> RepoProgress:
        moved = end_stage(progress, outcome, phases, stages)
        held = batch.state == "stopped" and is_relaunched(moved)
        return hold_stopped(moved) if held else moved

    return move_repo(batch, entry, change)


def fill_handoff(stage: StageSpec, values: Mapping[str, str]) -> str | None:
    """The prompt ``stage``'s handoff makes, its ``{repo}``, ``{path}`` and ``{summary}`` filled
    from ``values`` and its doubled braces made single; none if it has no handoff, or the prompt
    is blank."""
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
    """The ``batch`` once auto ended the stage its repository ``entry``, served at ``path``, runs or
    is stuck at, as ``ended`` says.

    If the stage ended ``done``, the prompt its handoff makes, as :func:`fill_handoff` fills it, is
    queued for the hub; otherwise ``batch`` is as it is.
    """
    stage = _find_ended_stage(batch, entry) if ended.outcome == AUTO_DONE else None
    values = {"repo": entry, "path": path, "summary": ended.summary}
    prompt = None if stage is None else fill_handoff(stage, values)
    return batch if prompt is None else queue_handoff(batch, prompt)


def _find_ended_stage(batch: BatchSummary, entry: str) -> StageSpec | None:
    """The stage of ``batch``, if it has a hub, that its repository ``entry`` runs or is stuck
    at, if it does."""
    progress = find_repo(batch, entry)
    if batch.spec.hub is None or progress is None or progress.state not in ("running", "stuck"):
        return None
    stages = batch.spec.stages
    return stages[progress.stage] if progress.stage < len(stages) else None


def end_handing_off(batch: BatchSummary, entry: str, ended: AutoEnded, path: str) -> BatchSummary:
    """The ``batch`` once auto ended the stage of its repository ``entry``, served at ``path``, as
    ``ended`` says: its handoff queued, as :func:`queue_stage_handoff` says, and the repository
    moved on, as :func:`end_repo` says."""
    handed = queue_stage_handoff(batch, entry, ended, path)
    return end_repo(handed, entry, ended.outcome, ended.phases)


def queue_handoff(batch: BatchSummary, prompt: str) -> BatchSummary:
    """The ``batch`` with ``prompt`` queued last for its hub."""
    queue = (*batch.handoff_queue, prompt)
    return _put_handoffs(batch, queue, batch.handoff_tasks, batch.handoffs)


def take_handoff(batch: BatchSummary, task_id: str | None) -> BatchSummary:
    """The ``batch`` once its first queued handoff was added to its hub as the task ``task_id``,
    noted until it lands or fails.

    A ``task_id`` of none, as when its id isn't known, isn't noted, so that task is never counted.
    """
    tasks = batch.handoff_tasks if task_id is None else (*batch.handoff_tasks, task_id)
    return _put_handoffs(batch, batch.handoff_queue[1:], tasks, batch.handoffs)


def refuse_handoff(batch: BatchSummary) -> BatchSummary:
    """The ``batch`` once its hub refused its first queued handoff: dropped, and counted failed."""
    counts = batch.handoffs.model_copy(update={"failed": batch.handoffs.failed + 1})
    return _put_handoffs(batch, batch.handoff_queue[1:], batch.handoff_tasks, counts)


def settle_handoffs(
    batch: BatchSummary,
    tasks: Sequence[TaskState],
    unlanded: Collection[str] | None,
    waiting: Collection[str],
) -> BatchSummary:
    """The ``batch`` with each hub task it handed off that has ended counted landed or failed, and
    no longer noted.

    A task among ``tasks`` has ended as :func:`settle_hub_task` tells, given the tasks ``unlanded``,
    if known, and those whose work is ``waiting``.
    """
    return _count_ended(batch, _find_ended(tasks, batch.handoff_tasks, unlanded, waiting))


def settle_released(
    batch: BatchSummary, released: Collection[str], unlanded: Collection[str]
) -> BatchSummary:
    """The ``batch`` with each hub task it handed off whose work was ``released`` counted, and no
    longer noted.

    That work waited for merges to resume, and landed or not; each is counted as
    :func:`settle_merge` tells, given the tasks ``unlanded``, those whose merge :func:`is_unmerged`.
    """
    ended = {
        task_id: settle_merge(task_id, unlanded)
        for task_id in batch.handoff_tasks
        if task_id in released
    }
    return _count_ended(batch, ended)


def _count_ended(batch: BatchSummary, ended: Mapping[str, HandoffOutcome]) -> BatchSummary:
    """The ``batch`` with each of its hub's tasks ``ended``, by id, counted as it ended, and no
    longer noted."""
    if not ended:
        return batch
    counts = _count_outcomes(batch.handoffs, tuple(ended.values()))
    left = tuple(task_id for task_id in batch.handoff_tasks if task_id not in ended)
    return _put_handoffs(batch, batch.handoff_queue, left, counts)


def _count_outcomes(counts: HandoffCounts, outcomes: Sequence[HandoffOutcome]) -> HandoffCounts:
    """The ``counts`` with each of ``outcomes`` counted landed or failed."""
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
    """The outcome of each of ``tasks`` among those ``handed`` off that has ended, by its id, as
    :func:`settle_hub_task` tells, given the tasks ``unlanded``, if known, and those whose work is
    ``waiting``."""
    return {
        task.id: outcome
        for task in tasks
        if task.id in handed
        for outcome in _settle_each(task, unlanded, waiting)
    }


def _settle_each(
    task: TaskState, unlanded: Collection[str] | None, waiting: Collection[str]
) -> tuple[HandoffOutcome, ...]:
    """The outcome of ``task``, as :func:`settle_hub_task` tells: none, or one outcome."""
    outcome = settle_hub_task(task, unlanded, waiting)
    return () if outcome is None else (outcome,)


def settle_hub_task(
    task: TaskState, unlanded: Collection[str] | None, waiting: Collection[str]
) -> HandoffOutcome | None:
    """The outcome of the hub's ``task``, if it has ended.

    A task that ended without its work done failed. A completed one is settled as
    :func:`settle_completed` tells, given the tasks ``unlanded``, if known, unless its work is among
    those ``waiting`` for merges to resume, which haven't ended until they land or fail to.
    """
    if task.status in _FAILED:
        return "failed"
    if task.status != "completed" or task.id in waiting:
        return None
    return settle_completed(task, unlanded)


def settle_completed(task: TaskState, unlanded: Collection[str] | None) -> HandoffOutcome | None:
    """The outcome of the hub's completed ``task``, by whether its work merged; none while that
    isn't known.

    Once its own ``merge`` is set, it landed only if that's ``merged``, as :func:`is_unmerged`
    holds. Otherwise it's settled as :func:`settle_merge` tells, given the tasks ``unlanded``, or
    not yet when those aren't known, as when the hub session's events couldn't be read.
    """
    if task.merge is not None:
        return "landed" if task.merge == "merged" else "failed"
    if unlanded is None:
        return None
    return settle_merge(task.id, unlanded)


def settle_merge(task_id: str, unlanded: Collection[str]) -> HandoffOutcome:
    """The outcome of the hub's completed task ``task_id``: failed if it's among the tasks
    ``unlanded``, whose merge left their work off the base, as :func:`is_unmerged` says, else
    landed."""
    return "failed" if task_id in unlanded else "landed"


def is_unmerged(merge: TaskMerged) -> bool:
    """Whether ``merge`` says its task's work isn't on the base: it didn't land, or was replayed
    on top, ``rebased``, but not merged, as when the base kept moving or the recheck of work
    waiting for merges to resume failed, leaving the work on the task's branch."""
    return merge.result != "merged"


def _put_handoffs(
    batch: BatchSummary, queue: tuple[str, ...], tasks: tuple[str, ...], counts: HandoffCounts
) -> BatchSummary:
    """The ``batch`` with its handoffs ``queue``, its hub ``tasks`` and their ``counts``, counting
    as queued as many as ``queue`` holds."""
    return batch.model_copy(
        update={
            "handoff_queue": queue,
            "handoff_tasks": tasks,
            "handoffs": counts.model_copy(update={"queued": len(queue)}),
        }
    )


def is_hub_needed(batch: BatchSummary, opening: HubOpening) -> bool:
    """Whether ``batch``'s hub session is to be opened, its hub having been opened as
    ``opening`` says: it has a hub and isn't stopped, and has handoffs queued, or, its hub not
    opened yet, is running or has handed off tasks yet to land or fail, to count them."""
    if batch.spec.hub is None or batch.state == "stopped":
        return False
    unopened = opening == "unopened" and (batch.state == "running" or bool(batch.handoff_tasks))
    return bool(batch.handoff_queue) or unopened
