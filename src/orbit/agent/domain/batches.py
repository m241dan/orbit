"""The rules of the batches the server keeps: what starting one keeps, when it's refused, where
a batch kept again goes among the others, and how a running batch moves on: which repositories
start next, where each stands after what's heard of it, when the batch is finished, and the words
its stages and reasons are given in."""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.batch_file import PathFacts, check_batch, drop_repeats, is_same_entry
from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    AUTO_DONE,
    AUTO_NOTHING_LANDED,
    AUTO_PHASE_CAP,
    AUTO_PLANNED_NOTHING,
    BUSY,
    INVALID,
    ActivateSession,
    AutoOutcome,
    CommandAccepted,
    CommandRefused,
    Event,
    NewSession,
    OwnershipTaken,
    SessionStateChanged,
    SessionSummary,
    WorkspaceEntry,
)
from orbit.protocol.batches import (
    BatchSpec,
    BatchState,
    BatchSummary,
    RepoProgress,
    RepoState,
    StageSpec,
    classify_entry,
    find_spec_problems,
)

LOCAL_BATCHES = "A local orbit works on one repository; run orbit serve to run batches."
"""Why a local orbit refuses batches."""

OWNED = "another orbit owns it"
SESSION_BUSY = "the open session is busy"
NOT_REPOSITORY = "not a git repository"
NOT_SERVED = "its workspace isn't served"
START_FAILED = "starting it failed"
"""The reasons a repository waits, or fails or is stuck, that the runner finds itself."""

IN_FLIGHT: frozenset[RepoState] = frozenset({"cloning", "waiting", "running"})
"""The repository states that take one of a batch's ``parallel`` places."""

SETTLED: frozenset[RepoState] = frozenset({"done", "stuck", "failed"})
"""The repository states a batch is finished with, once every repository is in one."""

_OUTCOMES: Mapping[AutoOutcome, str] = {
    AUTO_PHASE_CAP: "auto reached its phase cap without a message from you",
    AUTO_NOTHING_LANDED: "a phase landed nothing",
    AUTO_PLANNED_NOTHING: "the planner planned nothing more",
}
"""The words for each way auto stops short of a stage's goal."""


def check_batch_path(path: str, *, absolute: bool) -> None:
    """Refuse a batch naming the repository or hub at ``path`` as ``invalid`` unless it's
    ``absolute``."""
    if not absolute:
        raise Refused(INVALID, f"{path} isn't an absolute path; give the absolute path to it.")


def start_batch(
    spec: BatchSpec, kept: Sequence[BatchSummary], facts: Mapping[str, PathFacts]
) -> BatchSummary:
    """The batch ``spec`` starts, beside the batches ``kept``: running, with each repository
    queued at its first stage, but for one a batch among ``kept`` not finished (running or
    stopped) lists already, as the same entry or the same repository, as
    :func:`is_same_entry` tells, which fails ``in batch <name>``, naming the earliest such
    batch; finished at once if every repository fails so, as :func:`put_repo` settles it. An
    entry that repeats one before it, as :func:`drop_repeats` tells, is dropped, from
    the batch's spec too, as :func:`check_batch` warns it's ignored. The ``facts`` cover every
    path ``spec`` names, as :func:`check_batch` takes them, and the paths
    :func:`list_held_paths` lists of ``kept``.

    Raises :class:`Refused`, coded ``invalid`` with the first error's message, if ``spec``
    breaks a batch file's rules, by itself or given the ``facts`` of its paths, and ``busy`` if
    a batch among ``kept`` has its name.
    """
    _check_new_batch(spec, kept, facts)
    started = drop_repeats(spec, facts)
    taken = _list_taken_repos(kept)
    repos = tuple(_queue(entry, _find_holder(entry, taken, facts)) for entry in started.repos)
    state = _settle("running", settled=all(repo.state in SETTLED for repo in repos))
    return BatchSummary(name=spec.name, spec=started, state=state, repos=repos)


def list_held_paths(kept: Sequence[BatchSummary]) -> tuple[str, ...]:
    """The entries of the batches among ``kept`` not finished that are paths, whose facts
    :func:`start_batch` needs to tell a repository they hold reached by another path."""
    return tuple(
        dict.fromkeys(
            entry for entry, _ in _list_taken_repos(kept) if classify_entry(entry) == "path"
        )
    )


def put_batch(kept: Sequence[BatchSummary], batch: BatchSummary) -> tuple[BatchSummary, ...]:
    """The batches ``kept`` once ``batch`` is kept too: in place of the batch of its name, where
    that one is, or after them all if there's none, as the store keeps them."""
    if not any(other.name == batch.name for other in kept):
        return (*kept, batch)
    return tuple(batch if other.name == batch.name else other for other in kept)


def name_batch_session(name: str) -> str:
    """The name of the session the batch ``name`` runs in, in each of its repositories."""
    return f"batch: {name}"


def word_stage_message(stage: StageSpec) -> str:
    """The message the planner of a repository's batch session is given for ``stage``: its goal,
    then its definition of done."""
    return f"{stage.goal}\n\nDefinition of done: {stage.done}"


def word_outcome(outcome: AutoOutcome) -> str:
    """Why a repository is stuck after auto ended a stage with ``outcome``, in words."""
    return _OUTCOMES.get(outcome, f"auto stopped: {outcome}")


def pick_starts(batch: BatchSummary, starting: Collection[str]) -> tuple[RepoProgress, ...]:
    """``batch``'s queued repositories to start now, besides those whose entries are ``starting``
    already: as many as its ``parallel`` places left free by those in flight or starting, none
    unless it's running. The line is those picked up again after being stuck, queued past their
    first stage, then the rest, each in list order."""
    if batch.state != "running":
        return ()
    line = sorted(_list_queued(batch, starting), key=lambda repo: repo.stage == 0)
    return tuple(line[: max(batch.spec.parallel - _count_taken(batch, starting), 0)])


def _count_taken(batch: BatchSummary, starting: Collection[str]) -> int:
    """How many of ``batch``'s places its repositories in flight, or whose entries are
    ``starting``, take."""
    return sum(1 for repo in batch.repos if repo.state in IN_FLIGHT or repo.repo in starting)


def _list_queued(batch: BatchSummary, starting: Collection[str]) -> list[RepoProgress]:
    """``batch``'s queued repositories but those whose entries are ``starting``, in list
    order."""
    return [repo for repo in batch.repos if repo.state == "queued" and repo.repo not in starting]


def find_repo(batch: BatchSummary, entry: str) -> RepoProgress | None:
    """How far ``batch`` has got in the repository ``entry``, if it lists it."""
    return next((repo for repo in batch.repos if repo.repo == entry), None)


def put_repo(batch: BatchSummary, progress: RepoProgress) -> BatchSummary:
    """``batch`` with the repository ``progress`` names as ``progress`` says, finished once every
    repository is settled while it ran, and running again once one is no longer settled after
    it finished."""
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
    """``progress`` as its repository's URL is cloned."""
    return progress.model_copy(update={"state": "cloning", "reason": ""})


def mark_served(progress: RepoProgress, workspace_id: str, *, added: bool) -> RepoProgress:
    """``progress`` once its repository is served as ``workspace_id``, the batch having
    ``added`` it, or having added it before."""
    return progress.model_copy(
        update={"workspace_id": workspace_id, "added": progress.added or added}
    )


def mark_failed(progress: RepoProgress, reason: str) -> RepoProgress:
    """``progress`` once its repository can't run, for ``reason``."""
    return progress.model_copy(update={"state": "failed", "reason": reason})


def mark_waiting(progress: RepoProgress, reason: str) -> RepoProgress:
    """``progress`` while its repository waits, for ``reason``, to open its batch session."""
    return progress.model_copy(update={"state": "waiting", "reason": reason})


def mark_stuck(progress: RepoProgress, reason: str) -> RepoProgress:
    """``progress`` once its repository's stage stopped short of its goal, for ``reason``."""
    return progress.model_copy(update={"state": "stuck", "reason": reason})


def mark_running(progress: RepoProgress) -> RepoProgress:
    """``progress`` once its repository's planner is given its stage."""
    return progress.model_copy(update={"state": "running", "reason": ""})


def fail_start(progress: RepoProgress, reason: str) -> RepoProgress:
    """``progress`` once starting its repository failed partway, saying ``reason`` (or
    :data:`START_FAILED` if that's blank), freeing the place it took: a clone failed, a stage
    stuck, as its planner may not have it, and a repository waiting queued again; in any other
    state, nothing changes."""
    words = reason or START_FAILED
    match progress.state:
        case "cloning":
            return mark_failed(progress, words)
        case "running":
            return mark_stuck(progress, words)
        case "waiting":
            return progress.model_copy(update={"state": "queued", "reason": ""})
        case _:
            return progress


def end_stage(
    progress: RepoProgress, outcome: AutoOutcome, phases: int, stages: int
) -> RepoProgress:
    """``progress`` once auto ended its stage's goal with ``outcome`` after ``phases`` phases, in
    a batch of ``stages`` stages. Running, ``done`` runs the next stage, from its first phase,
    or makes it done after the last, and any other outcome makes it stuck, saying why. Stuck,
    ``done`` queues it at the next stage, or makes it done after the last. In any other state,
    nothing changes."""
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
    sessions: Mapping[tuple[str, str], str],
    workspace_id: str,
    session: str,
) -> tuple[tuple[str, str], ...]:
    """The repositories among ``batches``, each as its batch's name and its entry, that auto
    ending the goal of the session ``session`` of the workspace ``workspace_id`` moves on: those
    served there whose batch session, by ``sessions``, is that one."""
    return tuple(
        (batch.name, progress.repo)
        for batch in batches
        for progress in batch.repos
        if progress.workspace_id == workspace_id
        and sessions.get((batch.name, progress.repo)) == session
    )


def is_relaunched(moved: RepoProgress) -> bool:
    """Whether the repository ``moved`` is of, once an auto ending moved it on, starts its next
    stage: it's still running."""
    return moved.state == "running"


def move_repo(
    batch: BatchSummary, entry: str, change: Callable[[RepoProgress], RepoProgress]
) -> BatchSummary:
    """``batch`` with the repository ``entry`` as ``change`` makes it, as :func:`put_repo` puts
    it; ``batch`` as it is if it doesn't list ``entry``."""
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
    """How a repository of the batch ``batch`` served as ``workspace``, none once it isn't
    served, opens its batch session: it waits while another orbit owns the workspace or its open
    session, another, runs work; its batch session open already, it's attached to; else the
    saved one is activated, or a new one made."""
    if workspace is None:
        return Hold("stuck", NOT_SERVED)
    if workspace.read_only:
        return Hold("waiting", OWNED)
    return _choose_session_opening(workspace, name_batch_session(batch))


def _choose_session_opening(workspace: WorkspaceEntry, name: str) -> Hold | Open:
    """How the session ``name`` is opened in ``workspace``, as :func:`choose_opening` says, once
    no other orbit owns it."""
    current = find_open_session(workspace)
    if current is not None and current.name == name:
        return Open(current.id, None)
    if current is None or current.state == "running":
        return Hold("waiting", SESSION_BUSY)
    return Open(current.id, _pick_switch(workspace, name))


def _pick_switch(workspace: WorkspaceEntry, name: str) -> ActivateSession | NewSession:
    """What makes the session ``name`` the open one in ``workspace``: activating the saved one,
    if there is one, else making it."""
    saved = next((session for session in workspace.sessions if session.name == name), None)
    return NewSession(name=name) if saved is None else ActivateSession(session=saved.id)


def hold_repo(progress: RepoProgress, hold: Hold) -> RepoProgress:
    """``progress`` as ``hold`` says, waiting or stuck for its reason."""
    mark = mark_waiting if hold.state == "waiting" else mark_stuck
    return mark(progress, hold.reason)


def refuse_opening(progress: RepoProgress, code: str, reason: str) -> RepoProgress:
    """``progress`` once the host refused, coded ``code``, to open its batch session, saying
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
    """``batch``'s repositories waiting in the workspace ``workspace_id``, to start again once
    something there :func:`can_free_waiting`; none unless it's running."""
    if batch.state != "running":
        return ()
    return tuple(
        repo
        for repo in batch.repos
        if repo.state == "waiting" and repo.workspace_id == workspace_id
    )


def find_add_failure(
    answer: CommandAccepted | CommandRefused, workspace_id: str | None, facts: PathFacts
) -> str | None:
    """Why a repository whose path ``AddWorkspace`` answered with ``answer``, served then as
    ``workspace_id``, with the ``facts`` of its path, fails, if it does: the refusal's message,
    its workspace not served, or its not being a git repository."""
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


def _check_new_batch(
    spec: BatchSpec, kept: Sequence[BatchSummary], facts: Mapping[str, PathFacts]
) -> None:
    """Refuse ``spec`` as :func:`start_batch` says, if it breaks a rule, given the ``facts`` of
    its paths, or names one of ``kept``."""
    problems = (*find_spec_problems(spec), *check_batch(spec, facts))
    errors = [problem for problem in problems if problem.severity == "error"]
    if errors:
        raise Refused(INVALID, errors[0].message)
    if any(batch.name == spec.name for batch in kept):
        raise Refused(BUSY, f"A batch named {spec.name} exists.")


def _list_taken_repos(kept: Sequence[BatchSummary]) -> tuple[tuple[str, str], ...]:
    """Each repository entry of the batches among ``kept`` not finished, with the name of the
    batch that lists it, in the order they're kept."""
    return tuple(
        (progress.repo, batch.name)
        for batch in kept
        if batch.state != "finished"
        for progress in batch.repos
    )


def _find_holder(
    entry: str, taken: Sequence[tuple[str, str]], facts: Mapping[str, PathFacts]
) -> str | None:
    """The name of the first batch among the ``taken`` entries that has ``entry``, as
    :func:`is_same_entry` tells, if any."""
    return next((name for other, name in taken if is_same_entry(entry, other, facts)), None)


def _queue(entry: str, other: str | None) -> RepoProgress:
    """The repository ``entry`` of a batch just started: queued at its first stage, or failed
    if the batch ``other`` has it already."""
    state: RepoState = "queued" if other is None else "failed"
    reason = "" if other is None else f"in batch {other}"
    return RepoProgress(repo=entry, workspace_id=None, stage=0, state=state, reason=reason, phase=0)
