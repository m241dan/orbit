import itertools
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Protocol

from orbit.protocol import (
    PROTOCOL_VERSION,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    ErrorOccurred,
    Event,
    EventEnvelope,
    Hello,
    Snapshot,
    TaskChanged,
    TaskListChanged,
    TaskMerged,
    TaskState,
    Welcome,
    WorkspaceCloning,
    apply_list_change,
    replace_task,
)

CLIENT = "orbit-batch-runner"

UNANSWERED = "The connection to the control plane ended before it answered."


class Frontend(Protocol):
    """A connection to the control plane, as a frontend has: it takes commands, each in its
    envelope, streams events, and is closed once done with."""

    async def send(self, envelope: CommandEnvelope, /) -> None: ...

    def events(self) -> AsyncIterator[EventEnvelope]: ...

    async def close(self) -> None: ...


class Unanswered(Exception):
    pass


class Driver:
    """Sends commands on ``frontend`` one at a time, each answered before the next, noting the
    catalog, snapshots and task changes among the events it reads meanwhile."""

    def __init__(self, frontend: Frontend) -> None:
        self._frontend = frontend
        self._events = aiter(frontend.events())
        self._ids = itertools.count(1)
        self.catalog = Catalog(workspaces=(), agents=(), triggers=(), lanes=())
        self.viewed: str | None = None
        self.tasks: tuple[TaskState, ...] = ()
        self.waiting: tuple[str, ...] = ()
        self.merges: tuple[TaskMerged, ...] | None = ()

    async def greet(self) -> None:
        """Say Hello and read the catalog that follows. Raises :class:`Unanswered` when it's
        refused or the connection ends first."""
        answer = await self.ask(Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION))
        if isinstance(answer, CommandRefused):
            raise Unanswered(answer.message)
        await self._read(lambda event: event if isinstance(event, Catalog) else None)

    async def ask(self, command: Command) -> CommandAccepted | CommandRefused:
        """Send ``command`` and read until it's answered. Raises :class:`Unanswered` when the
        connection ends first."""
        command_id = f"batch-{next(self._ids)}"
        await self._frontend.send(CommandEnvelope(command_id=command_id, payload=command))
        return await self._read(lambda event: _pick_answer(event, command_id))

    async def ask_each(self, *commands: Command) -> CommandRefused | None:
        for command in commands:
            answer = await self.ask(command)
            if isinstance(answer, CommandRefused):
                return answer
        return None

    async def wait_for_clone(self, url: str) -> str | ErrorOccurred:
        """The workspace the clone of ``url`` is served as, once it is, or the error saying it
        failed. Raises :class:`Unanswered` when the connection ends first."""
        return await self._read(lambda event: _pick_clone(event, url))

    async def _read[T](self, pick: Callable[[Event], T | None]) -> T:
        async for envelope in self._events:
            event = envelope.payload
            if isinstance(event, Catalog):
                self.catalog = event
            elif isinstance(event, Snapshot):
                self.viewed = event.session.id
                self.tasks = event.tasks
                self.waiting = event.waiting_to_merge
                self.merges = _list_merges(event)
            elif isinstance(event, TaskListChanged | TaskChanged):
                self.tasks = _change_tasks(self.tasks, event)
            picked = pick(event)
            if picked is not None:
                return picked
        raise Unanswered(UNANSWERED)


@asynccontextmanager
async def open_driver(connect: Callable[[], Frontend]) -> AsyncIterator[Driver]:
    """A driver on a new connection from ``connect``, greeted, closed once the block ends."""
    frontend = connect()
    try:
        driver = Driver(frontend)
        await driver.greet()
        yield driver
    finally:
        await frontend.close()


def _pick_answer(event: Event, command_id: str) -> CommandAccepted | CommandRefused | None:
    if isinstance(event, Welcome) and event.command_id == command_id:
        return CommandAccepted(command_id=command_id)
    if isinstance(event, CommandAccepted | CommandRefused) and event.command_id == command_id:
        return event
    return None


def _pick_clone(event: Event, url: str) -> str | ErrorOccurred | None:
    if isinstance(event, WorkspaceCloning) and event.url == url and event.workspace is not None:
        return event.workspace
    if isinstance(event, ErrorOccurred) and event.url == url:
        return event
    return None


def _list_merges(snapshot: Snapshot) -> tuple[TaskMerged, ...] | None:
    if snapshot.transcript_unread:
        return None
    return tuple(
        envelope.payload
        for envelope in snapshot.transcript
        if isinstance(envelope.payload, TaskMerged)
    )


def _change_tasks(
    tasks: tuple[TaskState, ...], event: TaskListChanged | TaskChanged
) -> tuple[TaskState, ...]:
    if isinstance(event, TaskListChanged):
        return apply_list_change(tasks, event)
    return replace_task(tasks, event.task)
