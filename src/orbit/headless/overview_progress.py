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


class Step(Enum):
    WRITING = "Writing the overview…"
    VERIFYING = "Verifying…"
    LANDING = "Landing…"


RunStart = Literal["start", "leave"]


@dataclass(frozen=True)
class Landed:
    commit: str


@dataclass(frozen=True)
class Written:
    pass


@dataclass(frozen=True)
class Failed:
    message: str


Leftover = Literal["kept", "removed", "waiting", "bundle"]


@dataclass(frozen=True)
class Interrupted:
    agent: str | None
    leftover: Leftover = "kept"


type Outcome = Landed | Written | Failed | Interrupted


class ExitCode(IntEnum):
    DONE = 0
    FAILED = 1
    INTERRUPTED = 130


@dataclass(frozen=True)
class Interrupt:
    pass


type Item = EventEnvelope | LinkState | Interrupt | None

Phase = Literal["greeting", "attaching", "bootstrapping", "firing", "queued", "watching"]

_STEPS: Mapping[TaskStatus, Step] = {"running": Step.WRITING, "verifying": Step.VERIFYING}

_WRITER = Subject(
    "The overview writer's task",
    {
        "gave_up": "The overview writer",
        "unverified": "The overview",
        "error": "The overview writer",
    },
)

_PAUSES: Mapping[PauseReason, str] = {
    PAUSED_FOR_USAGE_LIMIT: "usage limit on {runtime}",
    PAUSED_FOR_API_UNAVAILABLE: "{runtime}'s API isn't answering",
}

CLOSED = "The connection to orbit closed before the overview was written."

NOTHING_QUEUED = "Orbit queued no overview-writer task."

QUEUED_FOR_OWNER = "Queued: the overview waits for the orbit that owns the repository."

TASK_REMOVED = "The overview writer's task was taken off the task list."

WAITING_TO_LAND = "Waiting to land: a merge hold is on."

UNLANDED = "The overview's work stopped waiting on the merge hold without landing."

NO_OPEN_SESSION = "The orbit running here has no open session in {repository}."

NOT_SERVED = (
    "The orbit running here doesn't serve {repository}; add it there, or stop that orbit to run"
    " orbit overview on its own."
)


@dataclass(frozen=True)
class Overview:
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
    waiting_to_merge: frozenset[str] = frozenset()
    held: Holding = "unheld"
    bundling: Bundling = "none"
    bootstrap: Bootstrap | None = None


@dataclass(frozen=True)
class Next:
    state: Overview
    commands: tuple[Command, ...] = ()
    lines: tuple[str, ...] = ()
    outcome: Outcome | None = None


def name_command(command: Command) -> str:
    if isinstance(command, AcceptTask):
        return f"overview-{command.type}-{command.task_id}"
    return f"overview-{command.type}"


_FIRE_ID = name_command(FireTrigger(trigger=OVERVIEW))
_RUN_ID = name_command(RunTasks())


def begin(
    repository: str,
    start: RunStart,
    client: str,
    bundling: Bundling = "none",
) -> Next:
    hello = Hello(client=client, protocol_version=PROTOCOL_VERSION)
    overview = Overview(repository, start, bundling=bundling)
    return Next(overview, (hello,))


def exit_code(outcome: Outcome) -> ExitCode:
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
    return strip_controls(_word_ending(outcome))


def _word_ending(outcome: Outcome) -> str:
    match outcome:
        case Landed(commit=commit):
            return f"Landed {OVERVIEW_PAGE} in {shorten_commit(commit)}."
        case Written():
            return f"Wrote {OVERVIEW_PAGE}."
        case Failed(message=message):
            return message
        case Interrupted(agent=agent, leftover=leftover):
            return _word_interruption(agent, leftover)
        case _:
            assert_never(outcome)


def _word_interruption(agent: str | None, leftover: Leftover) -> str:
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
    words = _PAUSES.get(reason)
    worded = reason if words is None else words.format(runtime=runtime or DEFAULT_RUNTIME)
    return strip_controls(worded)


def take(state: Overview, item: Item) -> Next:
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
    failure = word_link_failure(link)
    return Next(state) if failure is None else _fail(state, failure)


def _fail(state: Overview, message: str) -> Next:
    return Next(state, outcome=Failed(message))


def _stop_writer(state: Overview) -> Next:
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
    agent = find_bundle_agent(bootstrap, state.tasks.values(), state.agents)
    commands = () if agent is None else (CancelAgent(agent_id=agent),)
    return Next(state, commands, outcome=Interrupted(agent, "bundle"))


def _is_writer_done(state: Overview) -> bool:
    task = None if state.task is None else state.tasks.get(state.task)
    return state.held == "held" or (task is not None and task.status == "completed")


def _find_pending_writer(state: Overview) -> str | None:
    task = None if state.task is None else state.tasks.get(state.task)
    return task.id if task is not None and task.status == "pending" else None


def _take_event(state: Overview, event: Event) -> Next:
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
    if state.bootstrap is None:
        return Next(state)
    return _carry_bootstrap(state, take_bundle_event(state.bootstrap, event, _list_board(state)))


def _list_board(state: Overview) -> Board:
    return Board(state.tasks, state.waiting_to_merge)


def _carry_bootstrap(state: Overview, bundle: BundleNext) -> Next:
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
    if state.bootstrap is None:
        return _follow_task(state)
    return _carry_bootstrap(state, follow_bundle(state.bootstrap, _list_board(state)))


def _take_merge(state: Overview, merge: TaskMerged) -> Next:
    if state.bootstrap is not None:
        return _take_bundle_event(state, merge)
    if merge.task_id != state.task:
        return Next(state)
    return _follow_on(_step(replace(state, merge=merge), Step.LANDING), _follow_task)


def _map_by_id(tasks: Iterable[TaskState]) -> dict[str, TaskState]:
    return {task.id: task for task in tasks}


def find_workspace(workspaces: Sequence[WorkspaceEntry], repository: str) -> WorkspaceEntry | None:
    return next((entry for entry in workspaces if entry.path == repository), None)


def _take_catalog(state: Overview, workspaces: Sequence[WorkspaceEntry]) -> Next:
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
    if state.bundling == "none":
        return _fire(state)
    planner = next(
        (a.agent_id for a in agents if a.role == PLANNER and a.task_id == PLAN_TASK), None
    )
    bundle = start_bootstrap(state.bundling, _list_board(state), planner)
    return _carry_bootstrap(replace(state, phase="bootstrapping"), bundle)


def _fire(state: Overview) -> Next:
    return Next(replace(state, phase="firing"), (FireTrigger(trigger=OVERVIEW),))


def _follow_on(first: Next, more: Callable[[Overview], Next]) -> Next:
    second = more(first.state)
    commands, lines = first.commands + second.commands, first.lines + second.lines
    return Next(second.state, commands, lines, second.outcome)


def _take_answer(state: Overview, answer: CommandAccepted | CommandRefused) -> Next:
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
    return refusal.command_id == _RUN_ID and refusal.code == BUSY


def _watch_writer(state: Overview, disposition: Disposition) -> Next:
    writer = _find_writer_task(state.tasks.values())
    if writer is not None:
        return _follow_writer(state, writer)
    if disposition == QUEUED_UNTIL_OWNED:
        return Next(replace(state, phase="queued"), lines=(QUEUED_FOR_OWNER,))
    return _fail(state, NOTHING_QUEUED)


def _follow_tasks(state: Overview) -> Next:
    if state.phase != "queued":
        return _follow_bootstrap(state)
    writer = _find_writer_task(state.tasks.values())
    return Next(state) if writer is None else _follow_writer(state, writer)


def _follow_writer(state: Overview, writer: TaskState) -> Next:
    watching = replace(state, phase="watching", task=writer.id)
    starts = state.start == "start" and writer.status == "pending"
    return _follow_on(Next(watching, (RunTasks(),) if starts else ()), _follow_task)


def _find_writer_task(tasks: Iterable[TaskState]) -> TaskState | None:
    writers = [
        t for t in tasks if t.task.role == OVERVIEW_WRITER and t.status in UNSETTLED_STATUSES
    ]
    return writers[-1] if writers else None


def _follow_task(state: Overview) -> Next:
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
    if step == state.step or state.step == Step.LANDING:
        return Next(state)
    return Next(replace(state, step=step), lines=(step.value,))


def _end(state: Overview, task: TaskState) -> Next:
    if task.status != "completed":
        return _fail(state, word_ending(task, _WRITER))
    waiting: Waiting = "waiting" if task.id in state.waiting_to_merge else "not_waiting"
    landing = settle_landing(state.merge, waiting, state.held)
    if isinstance(landing, Unsettled):
        return _hold(state)
    return Next(state, outcome=_settle_landing(landing))


def _hold(state: Overview) -> Next:
    if state.held == "held":
        return Next(state)
    return Next(replace(state, held="held"), lines=(WAITING_TO_LAND,))


def _settle_landing(landing: Merged | InPlace | Unlanded) -> Outcome:
    match landing:
        case Merged(commit=commit):
            return Landed(commit)
        case InPlace():
            return Written()
        case Unlanded(merge=merge):
            return Failed(_word_unlanded(merge))
        case _:
            assert_never(landing)


def _word_unlanded(merge: TaskMerged | None) -> str:
    if merge is None:
        return UNLANDED
    return merge.detail or f"The overview's work didn't land ({merge.result})."


def _take_session_state(state: Overview, changed: SessionStateChanged) -> Next:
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
    if reason is None:
        return Next(replace(state, paused=None))
    if state.paused is not None:
        return Next(state)
    return Next(replace(state, paused=reason), lines=(_word_pause_line(reason, runtime, needs),))


def _word_pause_line(reason: PauseReason, runtime: str | None, needs: Sequence[str]) -> str:
    if reason == PAUSED_FOR_HABITAT:
        return f"{strip_controls(word_habitat_pause(needs))}."
    return f"Paused: {word_pause(reason, runtime)}; waiting."
