"""A stand-in for the connection ``orbit overview`` writes through, answering each command it's
sent with the events a scenario gives, and the protocol's messages its scenarios are made of."""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence

from orbit.protocol import (
    OVERVIEW,
    OVERVIEW_WRITER,
    Attach,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Event,
    EventEnvelope,
    Hello,
    LinkState,
    MergeResult,
    PauseReason,
    RunningAgent,
    SessionStateChanged,
    SessionSummary,
    Settings,
    Snapshot,
    TaskChanged,
    TaskMerged,
    TaskSpec,
    TaskState,
    TaskStatus,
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
