import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_progress import (
    Interrupt,
    Item,
    Next,
    Outcome,
    Overview,
    RunStart,
    take,
)
from orbit.headless.overview_run import OverviewRun, write_overview
from orbit.protocol import (
    OVERVIEW,
    OVERVIEW_WRITER,
    PLAN_TASK,
    PLANNER,
    PLANNER_ORIGIN,
    AgentStarted,
    AssistantMessage,
    Attach,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Connected,
    Ended,
    Event,
    EventEnvelope,
    HandshakeFailed,
    Hello,
    LinkState,
    MergeResult,
    PauseReason,
    Reconnecting,
    RunningAgent,
    SessionStateChanged,
    SessionSummary,
    Settings,
    Snapshot,
    Stopped,
    TaskChanged,
    TaskMerged,
    TasksChanged,
    TaskSpec,
    TaskState,
    TaskStatus,
    TokenRefused,
    TurnFinished,
    TurnStarted,
    Welcome,
    WorkspaceEntry,
)

REPOSITORY = "/home/me/code/project"
"""The repository the scenarios' ``orbit overview`` runs in."""

WORKSPACE = "workspace-1"
SESSION = "session-1"
"""The ids of the workspace at :data:`REPOSITORY` and of its open session."""

TASK = "task-1"
AGENT = "agent-1"
"""The ids of the overview writer's task and of the agent working on it."""

COMMIT = "0123456789abcdef0123456789abcdef01234567"
"""The commit the writer's work lands as."""

PLANNER_AGENT = "agent-planner"
"""The id of the planner's agent."""

PLANNED = "Proposed the bundle's tasks."
"""The planner's last message in its bootstrap turn."""

CLIENT = "orbit-overview test"
"""What the runs greet the control plane as."""

type Answer = Callable[[str], Sequence[Event]]
"""What answers a command, by the id it was sent with: the events the control plane tells."""


def accept(command_id: str) -> Sequence[Event]:
    return (CommandAccepted(command_id=command_id),)


def answering(*events: Event) -> Answer:
    return lambda command_id: (*events, *accept(command_id))


def refusing(code: str, message: str) -> Answer:
    return lambda command_id: (CommandRefused(command_id=command_id, code=code, message=message),)


def session_summary(paused_for: PauseReason | None = None) -> SessionSummary:
    return SessionSummary(id=SESSION, name="overview", active=True, paused_for=paused_for)


def catalog(
    sessions: tuple[SessionSummary, ...] = (session_summary(),), path: str = REPOSITORY
) -> Catalog:
    entry = WorkspaceEntry(id=WORKSPACE, label="project", path=path, sessions=sessions)
    return Catalog(workspaces=(entry,), agents=(), triggers=(), lanes=())


def snapshot(
    *tasks: TaskState,
    paused_for: PauseReason | None = None,
    waiting: tuple[str, ...] = (),
    agents: tuple[RunningAgent, ...] = (),
) -> Snapshot:
    return Snapshot(
        session=session_summary(paused_for),
        settings=Settings(),
        model_choices=(),
        busy={},
        tasks=tasks,
        steps=(),
        review=None,
        agents=agents,
        waiting_to_merge=waiting,
    )


def writer(status: TaskStatus, reason: str = "", task_id: str = TASK) -> TaskState:
    spec = TaskSpec(prompt="Update the project overview.", role=OVERVIEW_WRITER)
    return TaskState(id=task_id, task=spec, status=status, origin=OVERVIEW, reason=reason)


def changed(status: TaskStatus, reason: str = "") -> TaskChanged:
    return TaskChanged(task=writer(status, reason))


def merged(result: MergeResult = "merged", detail: str = "") -> TaskMerged:
    return TaskMerged(task_id=TASK, result=result, detail=detail, commit=COMMIT)


def paused(reason: PauseReason | None, runtime: str | None = None) -> SessionStateChanged:
    return SessionStateChanged(
        session=SESSION,
        active=True,
        state="running",
        viewers=1,
        paused_for=reason,
        paused_runtime=runtime,
    )


def holding(*waiting: str) -> SessionStateChanged:
    return paused(None).model_copy(update={"waiting_to_merge": waiting})


def greeting(command_id: str) -> Sequence[Event]:
    return greeting_at(REPOSITORY)(command_id)


def greeting_at(path: str) -> Answer:
    return lambda command_id: (
        Welcome(command_id=command_id, server_version="1.0"),
        catalog(path=path),
    )


def viewing(command_id: str) -> Sequence[Event]:
    return (snapshot(),)


GREETED: Mapping[type[Command], Answer] = {Hello: greeting, Attach: viewing}
"""The answers of a control plane serving the workspace at :data:`REPOSITORY`, with an empty open
session, to ``orbit overview``'s greeting; every other command is accepted, telling nothing."""


class FakeConnection:
    """A connection to a control plane that tells, on each command it's sent, what ``answers``
    gives for its type, after :data:`GREETED`'s answers, else accepts it; records the commands
    ``sent``, whether it was ``closed``, and tells its watchers each state its link is moved to."""

    def __init__(self, answers: Mapping[type[Command], Answer] | None = None) -> None:
        self.answers = {**GREETED, **(answers or {})}
        self.sent: list[CommandEnvelope] = []
        self.closed = False
        self._events: asyncio.Queue[EventEnvelope | None] = asyncio.Queue()
        self._watchers: list[Callable[[LinkState], None]] = []
        self._seq = 0

    @property
    def commands(self) -> list[Command]:
        return [envelope.payload for envelope in self.sent]

    async def send(self, envelope: CommandEnvelope, /) -> None:
        self.sent.append(envelope)
        answer = self.answers.get(type(envelope.payload), accept)
        for event in answer(envelope.command_id):
            self.tell(event)

    def tell(self, event: Event) -> None:
        self._seq += 1
        self._events.put_nowait(EventEnvelope(seq=self._seq, session=SESSION, payload=event))

    def end(self) -> None:
        self._events.put_nowait(None)

    def move_link(self, state: LinkState) -> None:
        for watcher in self._watchers:
            watcher(state)

    def watch(self, changed: Callable[[LinkState], None]) -> None:
        self._watchers.append(changed)

    async def events(self) -> AsyncIterator[EventEnvelope]:
        while (envelope := await self._events.get()) is not None:
            yield envelope

    async def close(self) -> None:
        self.closed = True


def bundle_task(task_id: str, status: TaskStatus = "draft", reason: str = "") -> TaskState:
    spec = TaskSpec(prompt=f"Write the {task_id} concept\n\n**Where**\ndocs/")
    return TaskState(
        id=task_id,
        task=spec,
        status=status,
        origin=PLANNER_ORIGIN,
        reason=reason,
        proposed_by=PLANNER,
    )


def bundle_changed(task_id: str, status: TaskStatus, reason: str = "") -> TaskChanged:
    return TaskChanged(task=bundle_task(task_id, status, reason))


def bundle_merged(task_id: str, result: MergeResult = "merged", detail: str = "") -> TaskMerged:
    return TaskMerged(task_id=task_id, result=result, detail=detail, commit=COMMIT)


PLANNER_STARTED = AgentStarted(agent_id=PLANNER_AGENT, role=PLANNER, task_id=PLAN_TASK)
"""The planner's agent starting."""


def planner_turn(*drafts: TaskState, last: str = PLANNED) -> tuple[Event, ...]:
    return (
        TurnStarted(turn_id="turn-1", agent_id=PLANNER_AGENT),
        TasksChanged(tasks=drafts),
        AssistantMessage(turn_id="turn-1", agent_id=PLANNER_AGENT, text=last),
        TurnFinished(turn_id="turn-1", agent_id=PLANNER_AGENT, reason="completed"),
    )


def proposing(*drafts: TaskState, last: str = PLANNED) -> Answer:
    return lambda command_id: (
        PLANNER_STARTED,
        *accept(command_id),
        *planner_turn(*drafts, last=last),
    )


def in_turn(*answers: Answer) -> Answer:
    left = list(answers)
    return lambda command_id: left.pop(0)(command_id) if left else accept(command_id)


class Ran:
    """A run of ``orbit overview`` through ``connection``, noting the ``lines`` it said, interrupted
    once :attr:`interrupted` is set."""

    def __init__(
        self,
        connection: FakeConnection,
        start: RunStart = "start",
        bundling: Bundling = "none",
    ) -> None:
        self.connection = connection
        self.lines: list[str] = []
        self.interrupted = asyncio.Event()
        self.run = OverviewRun(
            REPOSITORY,
            start,
            CLIENT,
            self.lines.append,
            self.interrupted,
            connection,
            bundling,
        )

    async def outcome(self) -> Outcome:
        return await asyncio.wait_for(write_overview(self.connection, self.run), 5)


@dataclass(frozen=True)
class Taken:
    commands: list[Command]
    lines: list[str]
    outcome: Outcome | None


def envelope(event: Event) -> EventEnvelope:
    return EventEnvelope(seq=1, session=SESSION, payload=event)


def as_item(item: Event | Item) -> Item:
    match item:
        case EventEnvelope() | Interrupt() | None:
            return item
        case (
            Connected() | Reconnecting() | Stopped() | TokenRefused() | Ended() | HandshakeFailed()
        ):
            return item
        case _:
            return envelope(item)


def take_all(state: Overview, *items: Event | Item) -> Taken:
    commands: list[Command] = []
    lines: list[str] = []
    step = Next(state)
    for item in items:
        step = take(step.state, as_item(item))
        commands += step.commands
        lines += step.lines
        if step.outcome is not None:
            break
    return Taken(commands, lines, step.outcome)
