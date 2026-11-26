"""A stand-in for the connection ``orbit overview`` writes through, answering each command it's
sent with the events a scenario gives, the protocol's messages its scenarios are made of, and a
way to run ``take`` over a run of them."""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_progress import (
    Committing,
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
    """The events accepting command ``command_id``."""
    return (CommandAccepted(command_id=command_id),)


def answering(*events: Event) -> Answer:
    """What tells ``events``, then accepts the command."""
    return lambda command_id: (*events, *accept(command_id))


def refusing(code: str, message: str) -> Answer:
    """What refuses the command, coded ``code``, as ``message`` says."""
    return lambda command_id: (CommandRefused(command_id=command_id, code=code, message=message),)


def session_summary(paused_for: PauseReason | None = None) -> SessionSummary:
    """The open session of the workspace at :data:`REPOSITORY`, its run paused for
    ``paused_for``, if given."""
    return SessionSummary(id=SESSION, name="overview", active=True, paused_for=paused_for)


def catalog(
    sessions: tuple[SessionSummary, ...] = (session_summary(),), path: str = REPOSITORY
) -> Catalog:
    """A catalog of the one workspace, at ``path``, with ``sessions``."""
    entry = WorkspaceEntry(id=WORKSPACE, label="project", path=path, sessions=sessions)
    return Catalog(workspaces=(entry,), agents=(), triggers=(), lanes=())


def snapshot(
    *tasks: TaskState,
    paused_for: PauseReason | None = None,
    waiting: tuple[str, ...] = (),
    agents: tuple[RunningAgent, ...] = (),
) -> Snapshot:
    """The snapshot of the open session, holding ``tasks`` and the ``agents`` running on them,
    its run paused for ``paused_for``, if given, and the work of the tasks ``waiting`` waiting for
    merge holds to lift."""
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
    """The overview writer's task ``task_id`` at ``status``, ended for ``reason``, if given."""
    spec = TaskSpec(prompt="Update the project overview.", role=OVERVIEW_WRITER)
    return TaskState(id=task_id, task=spec, status=status, origin=OVERVIEW, reason=reason)


def changed(status: TaskStatus, reason: str = "") -> TaskChanged:
    """The writer's task moving to ``status``, ended for ``reason``, if given."""
    return TaskChanged(task=writer(status, reason))


def merged(result: MergeResult = "merged", detail: str = "") -> TaskMerged:
    """The writer's work merged with ``result``, as ``detail`` says."""
    return TaskMerged(task_id=TASK, result=result, detail=detail, commit=COMMIT)


def paused(reason: PauseReason | None, runtime: str | None = None) -> SessionStateChanged:
    """The open session's run paused for ``reason`` on ``runtime``, or running on for none."""
    return SessionStateChanged(
        session=SESSION,
        active=True,
        state="running",
        viewers=1,
        paused_for=reason,
        paused_runtime=runtime,
    )


def holding(*waiting: str) -> SessionStateChanged:
    """The open session's run going on, with the work of the tasks ``waiting`` waiting for merge
    holds to lift."""
    return paused(None).model_copy(update={"waiting_to_merge": waiting})


def greeting(command_id: str) -> Sequence[Event]:
    """What a control plane serving the workspace at :data:`REPOSITORY` tells on ``Hello``
    ``command_id``: welcome, then its catalog."""
    return greeting_at(REPOSITORY)(command_id)


def greeting_at(path: str) -> Answer:
    """What a control plane serving the workspace at ``path`` tells on ``Hello``: welcome, then
    its catalog."""
    return lambda command_id: (
        Welcome(command_id=command_id, server_version="1.0"),
        catalog(path=path),
    )


def viewing(command_id: str) -> Sequence[Event]:
    """What a control plane tells on ``Attach``: the open session's snapshot."""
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
        """The commands sent, in order."""
        return [envelope.payload for envelope in self.sent]

    async def send(self, envelope: CommandEnvelope, /) -> None:
        self.sent.append(envelope)
        answer = self.answers.get(type(envelope.payload), accept)
        for event in answer(envelope.command_id):
            self.tell(event)

    def tell(self, event: Event) -> None:
        """Tell ``event``, in the open session."""
        self._seq += 1
        self._events.put_nowait(EventEnvelope(seq=self._seq, session=SESSION, payload=event))

    def end(self) -> None:
        """End the events."""
        self._events.put_nowait(None)

    def move_link(self, state: LinkState) -> None:
        """Tell the watchers the link moved to ``state``."""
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
    """The bundle task ``task_id`` the planner proposed, at ``status``, ended for ``reason``, if
    given, its title ``Write the <task_id> concept``."""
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
    """Bundle task ``task_id`` moving to ``status``, ended for ``reason``, if given."""
    return TaskChanged(task=bundle_task(task_id, status, reason))


def bundle_merged(task_id: str, result: MergeResult = "merged", detail: str = "") -> TaskMerged:
    """Bundle task ``task_id``'s work merged with ``result``, as ``detail`` says."""
    return TaskMerged(task_id=task_id, result=result, detail=detail, commit=COMMIT)


PLANNER_STARTED = AgentStarted(agent_id=PLANNER_AGENT, role=PLANNER, task_id=PLAN_TASK)
"""The planner's agent starting."""


def planner_turn(*drafts: TaskState, last: str = PLANNED) -> tuple[Event, ...]:
    """The planner's turn, proposing ``drafts`` and saying ``last`` last, then ending."""
    return (
        TurnStarted(turn_id="turn-1", agent_id=PLANNER_AGENT),
        TasksChanged(tasks=drafts),
        AssistantMessage(turn_id="turn-1", agent_id=PLANNER_AGENT, text=last),
        TurnFinished(turn_id="turn-1", agent_id=PLANNER_AGENT, reason="completed"),
    )


def proposing(*drafts: TaskState, last: str = PLANNED) -> Answer:
    """What sending the planner a message tells: its agent starting, the command accepted, then
    its turn proposing ``drafts`` and saying ``last`` last."""
    return lambda command_id: (
        PLANNER_STARTED,
        *accept(command_id),
        *planner_turn(*drafts, last=last),
    )


def in_turn(*answers: Answer) -> Answer:
    """What answers each command sent with the next of ``answers``, and accepts any after."""
    left = list(answers)
    return lambda command_id: left.pop(0)(command_id) if left else accept(command_id)


class Ran:
    """A run of ``orbit overview`` through ``connection``, starting the run its task waits in as
    ``start`` says, keeping its work as ``committing`` says and bootstrapping the docs bundle as
    ``bundling`` says, the ``lines`` it said, interrupted once :attr:`interrupted` is set."""

    def __init__(
        self,
        connection: FakeConnection,
        start: RunStart = "start",
        committing: Committing = "commit",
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
            committing,
            bundling,
        )

    async def outcome(self) -> Outcome:
        """How the run ended, within a few seconds."""
        return await asyncio.wait_for(write_overview(self.connection, self.run), 5)


@dataclass(frozen=True)
class Taken:
    """What ``orbit overview`` did on a run of items: the ``commands`` it sent and the ``lines``
    it said, in order, and how it ended, its ``outcome``, if it did."""

    commands: list[Command]
    lines: list[str]
    outcome: Outcome | None


def envelope(event: Event) -> EventEnvelope:
    """``event`` in the open session's envelope."""
    return EventEnvelope(seq=1, session=SESSION, payload=event)


def as_item(item: Event | Item) -> Item:
    """``item``, an event in its envelope."""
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
    """What ``orbit overview`` at ``state`` does on each of ``items``, an event standing for its
    envelope, until it ends."""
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
