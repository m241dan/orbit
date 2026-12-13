"""What ``orbit overview`` makes of what a control plane tells it: the commands it sends, the line
it prints for each step and each pause, and how it ends, with its exit code."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, IntEnum
from typing import Literal, assert_never

from orbit.headless.bundle_progress import (
    Board,
    Bootstrap,
    Bootstrapped,
    BundleFailed,
    BundleNext,
    Bundling,
    find_bundle_agent,
    follow_bundle,
    start_bootstrap,
    take_bundle_event,
)
from orbit.headless.task_landing import (
    Holding,
    InPlace,
    Merged,
    Subject,
    Unlanded,
    Unsettled,
    Waiting,
    settle_landing,
    word_ending,
)
from orbit.protocol import (
    BUSY,
    DEFAULT_RUNTIME,
    OVERVIEW,
    OVERVIEW_PAGE,
    OVERVIEW_WRITER,
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_HABITAT,
    PAUSED_FOR_USAGE_LIMIT,
    PLAN_TASK,
    PLANNER,
    PROTOCOL_VERSION,
    QUEUED_UNTIL_OWNED,
    UNSETTLED_STATUSES,
    AcceptTask,
    AgentStarted,
    Attach,
    CancelAgent,
    Catalog,
    Command,
    CommandAccepted,
    CommandRefused,
    Connected,
    Disposition,
    Ended,
    Event,
    EventEnvelope,
    FireTrigger,
    HandshakeFailed,
    Hello,
    LinkState,
    PauseReason,
    Reconnecting,
    RemoveTask,
    RunningAgent,
    RunTasks,
    SessionStateChanged,
    Snapshot,
    Stopped,
    TaskChanged,
    TaskMerged,
    TasksChanged,
    TaskState,
    TaskStatus,
    TokenRefused,
    WorkspaceEntry,
)
from orbit.protocol.habitats import word_habitat_pause
from orbit.wording import shorten_commit, strip_controls

OVERVIEW_SESSION = "overview"
"""The name of the session ``orbit overview`` starts when it runs orbit itself."""


class Step(Enum):
    """A step of the overview writer's task, by the line that says it began."""

    WRITING = "Writing the overview…"
    VERIFYING = "Verifying…"
    LANDING = "Landing…"


RunStart = Literal["start", "leave"]
"""Whether ``orbit overview`` starts the run its task waits in, as ``RunTasks`` does: ``start``
when it runs orbit itself, ``leave`` when it hands the task to the orbit running here."""

Committing = Literal["commit", "no_commit"]
"""Whether the overview writer's work lands as orbit's tasks' does, ``commit``, or is left in the
working tree uncommitted, ``no_commit``, as ``orbit overview --no-commit`` asks."""


@dataclass(frozen=True)
class Landed:
    """The overview's work landed on the base branch as ``commit``."""

    commit: str


@dataclass(frozen=True)
class Written:
    """The overview was written in place, with nothing committed, as outside git, or as
    ``committing`` asked."""

    committing: Committing = "commit"


@dataclass(frozen=True)
class Failed:
    """The overview wasn't written, or its work didn't land, as ``message`` says."""

    message: str


Leftover = Literal["kept", "removed", "waiting", "bundle"]
"""What ``orbit overview``, interrupted, left of the writer's task: the task list as it was,
``kept``; the task still to run taken off the list, ``removed``; the task's completed work
waiting for a merge hold to lift, ``waiting``; or no task, as it was bootstrapping the docs
bundle, ``bundle``."""


@dataclass(frozen=True)
class Interrupted:
    """The user interrupted ``orbit overview``, stopping the overview writer's agent ``agent``,
    if one was running, and leaving the writer's task as ``leftover`` says."""

    agent: str | None
    leftover: Leftover = "kept"


type Outcome = Landed | Written | Failed | Interrupted
"""How ``orbit overview`` ended."""


class ExitCode(IntEnum):
    """The status ``orbit overview`` exits with: the overview landed or was written, it failed or
    couldn't land, or the user interrupted it."""

    DONE = 0
    FAILED = 1
    INTERRUPTED = 130


@dataclass(frozen=True)
class Interrupt:
    """The user's Ctrl+C."""


type Item = EventEnvelope | LinkState | Interrupt | None
"""What comes to ``orbit overview`` as it waits: an event, a state its link to a control plane in
another process moved to, the user's Ctrl+C, or ``None`` once the events end."""

Phase = Literal["greeting", "attaching", "bootstrapping", "firing", "queued", "watching"]
"""Where ``orbit overview`` stands: waiting for the catalog after its ``Hello``, for the snapshot
of the session it attached to, bootstrapping the docs bundle, waiting for the answer to its
``FireTrigger``, for the orbit that owns the repository to add the writer's task its trigger
queued, or watching the writer's task."""

_STEPS: Mapping[TaskStatus, Step] = {"running": Step.WRITING, "verifying": Step.VERIFYING}
"""The step a task at each of these statuses is at."""

_WRITER = Subject(
    "The overview writer's task",
    {
        "gave_up": "The overview writer",
        "unverified": "The overview",
        "error": "The overview writer",
    },
)
"""Who the writer's task's ending is said of at each status."""

_PAUSES: Mapping[PauseReason, str] = {
    PAUSED_FOR_USAGE_LIMIT: "usage limit on {runtime}",
    PAUSED_FOR_API_UNAVAILABLE: "{runtime}'s API isn't answering",
}
"""Why a run paused for each of these reasons, in words, its runtime to fill in."""

CLOSED = "The connection to orbit closed before the overview was written."
"""Why ``orbit overview`` failed when the events ended before the writer's task did."""

NOTHING_QUEUED = "Orbit queued no overview-writer task."
"""Why ``orbit overview`` failed when its trigger fired but no writer's task waits."""

QUEUED_FOR_OWNER = "Queued: the overview waits for the orbit that owns the repository."
"""What says orbit queued the trigger, as it's read-only or taking ownership, so the writer's
task waits to be added until the orbit owns the repository."""

TASK_REMOVED = "The overview writer's task was taken off the task list."
"""Why ``orbit overview`` failed when the writer's task left the task list before it ended."""

WAITING_TO_LAND = "Waiting to land: a merge hold is on."
"""What says the writer's completed work waits in the coder's tree for a merge hold to lift."""

UNLANDED = "The overview's work stopped waiting on the merge hold without landing."
"""Why ``orbit overview`` failed when the writer's work stopped waiting to merge with no merge
told."""

NO_OPEN_SESSION = "The orbit running here has no open session in {repository}."
"""Why ``orbit overview`` failed when the workspace it serves has no active session."""

NOT_SERVED = (
    "The orbit running here doesn't serve {repository}; add it there, or stop that orbit to run"
    " orbit overview on its own."
)
"""Why ``orbit overview`` failed when the orbit running here doesn't serve its workspace."""


@dataclass(frozen=True)
class Overview:
    """Where ``orbit overview`` on the workspace at ``repository`` stands, starting the run its
    task waits in as ``start`` says and keeping its work as ``committing`` says: its ``phase``,
    the ``session`` it views, if it's known, that session's ``tasks`` by id, the id of the
    writer's ``task`` once it's known, the agent working on each task by task id, ``agents``, the
    ``step`` last said, the ``merge`` of the writer's work, once told, why its run is ``paused``,
    while it is, the ids of the tasks whose work is ``waiting_to_merge`` for merge holds to lift,
    whether the writer's work was said to wait, ``held``, whether it bootstraps the docs bundle
    first, as ``bundling`` says, and where that stands, ``bootstrap``, while it does."""

    repository: str
    start: RunStart
    phase: Phase = "greeting"
    session: str | None = None
    tasks: Mapping[str, TaskState] = field(default_factory=dict)
    task: str | None = None
    agents: Mapping[str, str] = field(default_factory=dict)
    step: Step | None = None
    merge: TaskMerged | None = None
    paused: PauseReason | None = None
    committing: Committing = "commit"
    waiting_to_merge: frozenset[str] = frozenset()
    held: Holding = "unheld"
    bundling: Bundling = "none"
    bootstrap: Bootstrap | None = None


@dataclass(frozen=True)
class Next:
    """What ``orbit overview`` does next: its ``state`` from now on, the ``commands`` it sends,
    the ``lines`` it prints and, once it ends, its ``outcome``."""

    state: Overview
    commands: tuple[Command, ...] = ()
    lines: tuple[str, ...] = ()
    outcome: Outcome | None = None


def name_command(command: Command) -> str:
    """The id ``orbit overview`` sends ``command`` with, by its type, and by the task it accepts
    for an ``AcceptTask``, as it sends one for each bundle task."""
    if isinstance(command, AcceptTask):
        return f"overview-{command.type}-{command.task_id}"
    return f"overview-{command.type}"


_FIRE_ID = name_command(FireTrigger(trigger=OVERVIEW))
_RUN_ID = name_command(RunTasks())


def begin(
    repository: str,
    start: RunStart,
    client: str,
    committing: Committing = "commit",
    bundling: Bundling = "none",
) -> Next:
    """What ``orbit overview`` on the workspace at ``repository``, starting the run its task
    waits in as ``start`` says, keeping its work as ``committing`` says and bootstrapping the docs
    bundle first as ``bundling`` says, does first: say ``Hello`` as ``client``."""
    hello = Hello(client=client, protocol_version=PROTOCOL_VERSION)
    overview = Overview(repository, start, committing=committing, bundling=bundling)
    return Next(overview, (hello,))


def exit_code(outcome: Outcome) -> ExitCode:
    """The status ``orbit overview`` exits with, having ended in ``outcome``."""
    match outcome:
        case Landed() | Written():
            return ExitCode.DONE
        case Failed():
            return ExitCode.FAILED
        case Interrupted():
            return ExitCode.INTERRUPTED
        case _:
            assert_never(outcome)


def word_outcome(outcome: Outcome) -> str:
    """The line ``orbit overview`` ends with, having ended in ``outcome``, without the control
    characters text from the control plane in it may hold."""
    return strip_controls(_word_ending(outcome))


def _word_ending(outcome: Outcome) -> str:
    """What says ``orbit overview`` ended in ``outcome``."""
    match outcome:
        case Landed(commit=commit):
            return f"Landed {OVERVIEW_PAGE} in {shorten_commit(commit)}."
        case Written(committing=committing):
            return _word_written(committing)
        case Failed(message=message):
            return message
        case Interrupted(agent=agent, leftover=leftover):
            return _word_interruption(agent, leftover)
        case _:
            assert_never(outcome)


def _word_written(committing: Committing) -> str:
    """What says the overview was written in place, noting it wasn't committed as ``committing``
    asked, if it did."""
    if committing == "no_commit":
        return f"Wrote {OVERVIEW_PAGE} (not committed)."
    return f"Wrote {OVERVIEW_PAGE}."


def _word_interruption(agent: str | None, leftover: Leftover) -> str:
    """What says the user interrupted ``orbit overview``, stopping the writer's ``agent``, if one
    was running, or else leaving its task as ``leftover`` says."""
    if leftover == "bundle":
        return "Interrupted while bootstrapping the docs bundle; the overview wasn't written."
    if agent is not None:
        return "Interrupted: the overview writer was stopped, its work kept as a stopped task's."
    if leftover == "waiting":
        return "Interrupted: the overview's work stays waiting and lands when the merge hold lifts."
    if leftover == "removed":
        return "Interrupted before the overview writer started; its task was taken off the list."
    return "Interrupted before the overview writer started."


def word_pause(reason: PauseReason, runtime: str | None) -> str:
    """Why a run paused for ``reason`` on ``runtime``, the default runtime if none, in words: the
    reason itself for one this orbit doesn't know, without the control characters the reason or
    the runtime may hold."""
    words = _PAUSES.get(reason)
    worded = reason if words is None else words.format(runtime=runtime or DEFAULT_RUNTIME)
    return strip_controls(worded)


def take(state: Overview, item: Item) -> Next:
    """What ``orbit overview``, standing at ``state``, does on ``item``."""
    match item:
        case None:
            return _fail(state, CLOSED)
        case Interrupt():
            return _stop_writer(state)
        case EventEnvelope(payload=event):
            return _take_event(state, event)
        case _:
            return _take_link(state, item)


def word_link_failure(link: LinkState) -> str | None:
    """Why the link to a control plane, now ``link``, failed for good; none while it's up or being
    retried."""
    match link:
        case Connected() | Reconnecting() | Stopped():
            return None
        case TokenRefused(message=message) | HandshakeFailed(message=message):
            return message
        case Ended(url=url, reason=reason):
            because = f": {reason}." if reason else "."
            return f"The connection to orbit at {url} ended{because}"
        case _:
            assert_never(link)


def _take_link(state: Overview, link: LinkState) -> Next:
    """What ``orbit overview`` at ``state`` does as its link moves to ``link``: fails once it
    fails for good."""
    failure = word_link_failure(link)
    return Next(state) if failure is None else _fail(state, failure)


def _fail(state: Overview, message: str) -> Next:
    """``orbit overview`` at ``state`` ending, failed as ``message`` says."""
    return Next(state, outcome=Failed(message))


def _stop_writer(state: Overview) -> Next:
    """``orbit overview`` at ``state`` ending on the user's Ctrl+C: leaving the writer's completed
    work waiting for a merge hold to lift, as nothing is left to stop; else stopping the writer's
    agent, if one is known, or else taking the writer's task off the list while it's still to
    run, so it doesn't write the overview later anyway; while bootstrapping the docs bundle,
    stopping the agent working on it, if one is known."""
    if state.bootstrap is not None:
        return _stop_bootstrap(state, state.bootstrap)
    if _is_writer_done(state):
        return Next(state, outcome=Interrupted(None, "waiting"))
    agent = None if state.task is None else state.agents.get(state.task)
    if agent is not None:
        return Next(state, (CancelAgent(agent_id=agent),), outcome=Interrupted(agent))
    pending = _find_pending_writer(state)
    if pending is None:
        return Next(state, outcome=Interrupted(None))
    return Next(state, (RemoveTask(task_id=pending),), outcome=Interrupted(None, "removed"))


def _stop_bootstrap(state: Overview, bootstrap: Bootstrap) -> Next:
    """``orbit overview`` at ``state`` ending on the user's Ctrl+C while bootstrapping the docs
    bundle at ``bootstrap``: stopping the agent working on it, the planner's or a bundle task's,
    if one is known."""
    agent = find_bundle_agent(bootstrap, state.tasks.values(), state.agents)
    commands = () if agent is None else (CancelAgent(agent_id=agent),)
    return Next(state, commands, outcome=Interrupted(agent, "bundle"))


def _is_writer_done(state: Overview) -> bool:
    """Whether the writer's task at ``state`` completed, or its work was said to wait for a merge
    hold to lift, so its agent has ended already."""
    task = None if state.task is None else state.tasks.get(state.task)
    return state.held == "held" or (task is not None and task.status == "completed")


def _find_pending_writer(state: Overview) -> str | None:
    """The id of the writer's task at ``state``, if it's known and still to run; none
    otherwise."""
    task = None if state.task is None else state.tasks.get(state.task)
    return task.id if task is not None and task.status == "pending" else None


def _take_event(state: Overview, event: Event) -> Next:
    """What ``orbit overview`` at ``state`` does on ``event``."""
    match event:
        case Catalog():
            return _take_catalog(state, event.workspaces)
        case Snapshot():
            return _take_snapshot(state, event)
        case CommandAccepted() | CommandRefused():
            return _take_answer(state, event)
        case SessionStateChanged():
            return _take_session_state(state, event)
        case _:
            return _take_task_event(state, event)


def _take_task_event(state: Overview, event: Event) -> Next:
    """What ``orbit overview`` at ``state`` does on ``event``, if it's about the task list."""
    match event:
        case TasksChanged(tasks=tasks):
            return _follow_tasks(replace(state, tasks=_map_by_id(tasks)))
        case TaskChanged(task=task):
            return _follow_tasks(replace(state, tasks={**state.tasks, task.id: task}))
        case AgentStarted(task_id=task_id, agent_id=agent_id):
            started = replace(state, agents={**state.agents, task_id: agent_id})
            return _take_bundle_event(started, event)
        case TaskMerged():
            return _take_merge(state, event)
        case _:
            return _take_bundle_event(state, event)


def _take_bundle_event(state: Overview, event: Event) -> Next:
    """What ``orbit overview`` at ``state`` does on ``event`` while it bootstraps the docs
    bundle; nothing otherwise."""
    if state.bootstrap is None:
        return Next(state)
    return _carry_bootstrap(state, take_bundle_event(state.bootstrap, event, _list_board(state)))


def _list_board(state: Overview) -> Board:
    """The task list of the session ``orbit overview`` at ``state`` views."""
    return Board(state.tasks, state.waiting_to_merge)


def _carry_bootstrap(state: Overview, bundle: BundleNext) -> Next:
    """``orbit overview`` at ``state`` doing what bootstrapping the docs bundle does next,
    ``bundle``: ending as it failed, or firing the overview trigger once it's done."""
    carried = Next(replace(state, bootstrap=bundle.bootstrap), bundle.commands, bundle.lines)
    match bundle.end:
        case None:
            return carried
        case BundleFailed(message=message):
            return replace(carried, outcome=Failed(message))
        case Bootstrapped():
            return _follow_on(carried, lambda done: _fire(replace(done, bootstrap=None)))
        case _:
            assert_never(bundle.end)


def _follow_bootstrap(state: Overview) -> Next:
    """What ``orbit overview`` at ``state`` does as the task list stands now, while it
    bootstraps the docs bundle, or as the writer's task stands otherwise."""
    if state.bootstrap is None:
        return _follow_task(state)
    return _carry_bootstrap(state, follow_bundle(state.bootstrap, _list_board(state)))


def _take_merge(state: Overview, merge: TaskMerged) -> Next:
    """What ``orbit overview`` at ``state`` does on ``merge`` of a task's work: says the writer's
    is landing, noting how it merged, then ends if its task completed already, as work held back
    by a merge hold merges after it did; while bootstrapping the docs bundle, it's a bundle task's
    merge."""
    if state.bootstrap is not None:
        return _take_bundle_event(state, merge)
    if merge.task_id != state.task:
        return Next(state)
    return _follow_on(_step(replace(state, merge=merge), Step.LANDING), _follow_task)


def _map_by_id(tasks: Iterable[TaskState]) -> dict[str, TaskState]:
    """``tasks`` by id, in order."""
    return {task.id: task for task in tasks}


def find_workspace(workspaces: Sequence[WorkspaceEntry], repository: str) -> WorkspaceEntry | None:
    """The workspace among ``workspaces`` at ``repository``; none if none is."""
    return next((entry for entry in workspaces if entry.path == repository), None)


def _take_catalog(state: Overview, workspaces: Sequence[WorkspaceEntry]) -> Next:
    """What ``orbit overview`` at ``state`` does on a catalog of ``workspaces``: attach to the
    active session of the one at its repository, once greeted; fails if it isn't served or has no
    active session."""
    if state.phase != "greeting":
        return Next(state)
    entry = find_workspace(workspaces, state.repository)
    if entry is None:
        return _fail(state, NOT_SERVED.format(repository=state.repository))
    active = next((summary for summary in entry.sessions if summary.active), None)
    if active is None:
        return _fail(state, NO_OPEN_SESSION.format(repository=state.repository))
    attach = Attach(workspace=entry.id, session=active.id)
    return Next(replace(state, phase="attaching"), (attach,))


def _take_snapshot(state: Overview, snapshot: Snapshot) -> Next:
    """What ``orbit overview`` at ``state`` does on ``snapshot`` of the session it views: take its
    tasks, agents, work waiting to merge and pause, then, once attached, bootstrap the docs
    bundle if it's to or else fire the overview trigger, or else follow what it's following."""
    summary = snapshot.session
    viewed = replace(
        state,
        session=summary.id,
        tasks=_map_by_id(snapshot.tasks),
        agents={agent.task_id: agent.agent_id for agent in snapshot.agents},
        waiting_to_merge=frozenset(snapshot.waiting_to_merge),
    )
    paused = _note_pause(viewed, summary.paused_for, summary.paused_runtime, summary.paused_needs)
    if state.phase != "attaching":
        return _follow_on(paused, _follow_tasks)
    return _follow_on(paused, lambda attached: _start_work(attached, snapshot.agents))


def _start_work(state: Overview, agents: Iterable[RunningAgent]) -> Next:
    """``orbit overview`` at ``state``, just attached to a session where ``agents`` run,
    bootstrapping the docs bundle first if it's to, else firing the overview trigger."""
    if state.bundling == "none":
        return _fire(state)
    planner = next(
        (a.agent_id for a in agents if a.role == PLANNER and a.task_id == PLAN_TASK), None
    )
    bundle = start_bootstrap(state.bundling, _list_board(state), planner)
    return _carry_bootstrap(replace(state, phase="bootstrapping"), bundle)


def _fire(state: Overview) -> Next:
    """``orbit overview`` at ``state`` firing the overview trigger."""
    return Next(replace(state, phase="firing"), (FireTrigger(trigger=OVERVIEW),))


def _follow_on(first: Next, more: Callable[[Overview], Next]) -> Next:
    """``first``, which doesn't end, then what ``more`` does from its state."""
    second = more(first.state)
    commands, lines = first.commands + second.commands, first.lines + second.lines
    return Next(second.state, commands, lines, second.outcome)


def _take_answer(state: Overview, answer: CommandAccepted | CommandRefused) -> Next:
    """What ``orbit overview`` at ``state`` does on ``answer`` to a command: follow the writer's
    task once its trigger fired; fails on any of its commands refused, but a ``RunTasks`` refused
    as a run is going already."""
    if isinstance(answer, CommandAccepted):
        return (
            _watch_writer(state, answer.disposition)
            if answer.command_id == _FIRE_ID
            else Next(state)
        )
    if not answer.command_id.startswith("overview-") or _is_run_going(answer):
        return Next(state)
    return _fail(state, answer.message)


def _is_run_going(refusal: CommandRefused) -> bool:
    """Whether ``refusal`` refused ``orbit overview``'s ``RunTasks`` as a run is going already,
    which runs the writer's task in its turn."""
    return refusal.command_id == _RUN_ID and refusal.code == BUSY


def _watch_writer(state: Overview, disposition: Disposition) -> Next:
    """What ``orbit overview`` at ``state`` does once its trigger was accepted with
    ``disposition``: follow the writer's task yet to settle, pending, running or verifying, the
    last on the list; when there's none, wait for it if orbit queued the trigger until it owns
    the repository, saying so, and fail otherwise."""
    writer = _find_writer_task(state.tasks.values())
    if writer is not None:
        return _follow_writer(state, writer)
    if disposition == QUEUED_UNTIL_OWNED:
        return Next(replace(state, phase="queued"), lines=(QUEUED_FOR_OWNER,))
    return _fail(state, NOTHING_QUEUED)


def _follow_tasks(state: Overview) -> Next:
    """What ``orbit overview`` at ``state`` does as the task list stands now: pick up the
    writer's task once one is to run or running, while waiting for the trigger orbit queued until
    it owns the repository, or else follow the bundle tasks or the writer's task."""
    if state.phase != "queued":
        return _follow_bootstrap(state)
    writer = _find_writer_task(state.tasks.values())
    return Next(state) if writer is None else _follow_writer(state, writer)


def _follow_writer(state: Overview, writer: TaskState) -> Next:
    """``orbit overview`` at ``state`` following ``writer``, the writer's task, starting the run
    it waits in if it's to."""
    watching = replace(state, phase="watching", task=writer.id)
    starts = state.start == "start" and writer.status == "pending"
    return _follow_on(Next(watching, (RunTasks(),) if starts else ()), _follow_task)


def _find_writer_task(tasks: Iterable[TaskState]) -> TaskState | None:
    """The last of ``tasks`` the overview writer takes that's yet to settle: pending, running or
    verifying; none if there's none."""
    writers = [
        t for t in tasks if t.task.role == OVERVIEW_WRITER and t.status in UNSETTLED_STATUSES
    ]
    return writers[-1] if writers else None


def _follow_task(state: Overview) -> Next:
    """What ``orbit overview`` at ``state`` does as the writer's task, if it's known, stands now:
    say the step it's at, or end as it ended; fails if it left the list."""
    if state.task is None:
        return Next(state)
    task = state.tasks.get(state.task)
    if task is None:
        return _fail(state, TASK_REMOVED)
    step = _STEPS.get(task.status)
    if step is not None:
        return _step(state, step)
    return _end(state, task) if task.status not in UNSETTLED_STATUSES else Next(state)


def _step(state: Overview, step: Step) -> Next:
    """``orbit overview`` at ``state`` saying the writer's task is at ``step``, unless it said so
    last or its work was merged, which ends the steps."""
    if step == state.step or state.step == Step.LANDING:
        return Next(state)
    return Next(replace(state, step=step), lines=(step.value,))


def _end(state: Overview, task: TaskState) -> Next:
    """``orbit overview`` at ``state`` ending as the writer's ``task`` ended: once it completed,
    waiting while its work waits for a merge hold to lift unmerged, else settled as
    :func:`_settle_landing` says; failed, saying why, if it ended otherwise."""
    if task.status != "completed":
        return _fail(state, word_ending(task, _WRITER))
    waiting: Waiting = "waiting" if task.id in state.waiting_to_merge else "not_waiting"
    landing = settle_landing(state.merge, waiting, state.held)
    if isinstance(landing, Unsettled):
        return _hold(state)
    return Next(state, outcome=_settle_landing(landing, state.committing))


def _hold(state: Overview) -> Next:
    """``orbit overview`` at ``state`` waiting for the writer's completed work to merge once the
    merge hold lifts, saying so once."""
    if state.held == "held":
        return Next(state)
    return Next(replace(state, held="held"), lines=(WAITING_TO_LAND,))


def _settle_landing(landing: Merged | InPlace | Unlanded, committing: Committing) -> Outcome:
    """What the writer's completed work, kept as ``committing`` says, came to as its ``landing``
    says: landed once merged; written in place; else failed, saying why its work stays on its
    branch, or that it stopped waiting on the merge hold."""
    match landing:
        case Merged(commit=commit):
            return Landed(commit)
        case InPlace():
            return Written(committing)
        case Unlanded(merge=merge):
            return Failed(_word_unlanded(merge))
        case _:
            assert_never(landing)


def _word_unlanded(merge: TaskMerged | None) -> str:
    """Why the writer's work didn't land, as ``merge`` says."""
    if merge is None:
        return UNLANDED
    return merge.detail or f"The overview's work didn't land ({merge.result})."


def _take_session_state(state: Overview, changed: SessionStateChanged) -> Next:
    """What ``orbit overview`` at ``state`` does as a session's state ``changed``: notes a pause
    of the one it views and the work waiting there to merge, then follows the writer's task, whose
    work may wait or have stopped waiting. Orbit tells the work waiting before the task completed,
    and following the task on either event settles it whichever comes first."""
    if changed.session != state.session:
        return Next(state)
    tracked = replace(state, waiting_to_merge=frozenset(changed.waiting_to_merge))
    return _follow_on(
        _note_pause(tracked, changed.paused_for, changed.paused_runtime, changed.paused_needs),
        _follow_bootstrap,
    )


def _note_pause(
    state: Overview, reason: PauseReason | None, runtime: str | None, needs: Sequence[str]
) -> Next:
    """``orbit overview`` at ``state`` as its session's run is paused for ``reason`` on
    ``runtime``, or waiting for the habitat to gain ``needs``, or isn't for none: a pause is
    said once, as it begins."""
    if reason is None:
        return Next(replace(state, paused=None))
    if state.paused is not None:
        return Next(state)
    return Next(replace(state, paused=reason), lines=(_word_pause_line(reason, runtime, needs),))


def _word_pause_line(reason: PauseReason, runtime: str | None, needs: Sequence[str]) -> str:
    """The line saying a run paused for ``reason`` on ``runtime``, or waiting for the habitat
    to gain ``needs``, without the control characters they may hold."""
    if reason == PAUSED_FOR_HABITAT:
        return f"{strip_controls(word_habitat_pause(needs))}."
    return f"Paused: {word_pause(reason, runtime)}; waiting."
