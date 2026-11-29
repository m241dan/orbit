"""Driving the workspace hosts as a frontend would, for the batch runner: a connection to the
control plane, greeted, sending one command at a time and reading each one's outcome, noting
the catalog as it changes and the clones it waits for."""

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
    TaskMerged,
    TasksChanged,
    TaskState,
    Welcome,
    WorkspaceCloning,
)

CLIENT = "orbit-batch-runner"
"""What the batch runner greets the control plane as."""

UNANSWERED = "The connection to the control plane ended before it answered."
"""Why a command the batch runner sent went unanswered."""


class Frontend(Protocol):
    """A connection to the control plane, as a frontend has: it takes commands, each in its
    envelope, streams events, and is closed once done with."""

    async def send(self, envelope: CommandEnvelope, /) -> None: ...

    def events(self) -> AsyncIterator[EventEnvelope]: ...

    async def close(self) -> None: ...


class Unanswered(Exception):
    """The control plane didn't answer a command, as its message says: the connection ended, or
    it refused the greeting."""


class Driver:
    """Sends commands on ``frontend`` one at a time, each answered before the next, and notes
    among the events it reads meanwhile the latest :attr:`catalog` and the session the latest
    snapshot is of, the one it :attr:`viewed` last, if any, with the :attr:`tasks` it held, as
    the task changes read since say they are, the ids of those whose work was :attr:`waiting`
    for merges to resume, and the :attr:`merges` its transcript logged, oldest first, none when
    it couldn't be read, as its ``transcript_unread`` says."""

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
        """Say Hello and read the catalog that follows; raises :class:`Unanswered` if it's
        refused or the connection ends first."""
        answer = await self.ask(Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION))
        if isinstance(answer, CommandRefused):
            raise Unanswered(answer.message)
        await self._read(lambda event: event if isinstance(event, Catalog) else None)

    async def ask(self, command: Command) -> CommandAccepted | CommandRefused:
        """Send ``command`` and read until it's answered: accepted, welcomed for a Hello, or
        refused; raises :class:`Unanswered` if the connection ends first."""
        command_id = f"batch-{next(self._ids)}"
        await self._frontend.send(CommandEnvelope(command_id=command_id, payload=command))
        return await self._read(lambda event: _pick_answer(event, command_id))

    async def ask_each(self, *commands: Command) -> CommandRefused | None:
        """Send each of ``commands`` in turn, as :meth:`ask` does, stopping at the first that's
        refused: its refusal, or none once every one is accepted."""
        for command in commands:
            answer = await self.ask(command)
            if isinstance(answer, CommandRefused):
                return answer
        return None

    async def wait_for_clone(self, url: str) -> str | ErrorOccurred:
        """The workspace the clone of ``url`` is served as, once it is, or the error saying it
        failed; raises :class:`Unanswered` if the connection ends first."""
        return await self._read(lambda event: _pick_clone(event, url))

    async def _read[T](self, pick: Callable[[Event], T | None]) -> T:
        """The first of what ``pick`` makes of the events read that isn't none, noting each
        catalog, snapshot and task change; raises :class:`Unanswered` if they end first."""
        async for envelope in self._events:
            event = envelope.payload
            if isinstance(event, Catalog):
                self.catalog = event
            elif isinstance(event, Snapshot):
                self.viewed = event.session.id
                self.tasks = event.tasks
                self.waiting = event.waiting_to_merge
                self.merges = _list_merges(event)
            elif isinstance(event, TasksChanged | TaskChanged):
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
    """The answer ``event`` is to the command sent as ``command_id``, if it is one: a Welcome
    counts as accepted."""
    if isinstance(event, Welcome) and event.command_id == command_id:
        return CommandAccepted(command_id=command_id)
    if isinstance(event, CommandAccepted | CommandRefused) and event.command_id == command_id:
        return event
    return None


def _pick_clone(event: Event, url: str) -> str | ErrorOccurred | None:
    """The workspace ``event`` says the clone of ``url`` is served as, or ``event`` itself if
    it says the clone failed."""
    if isinstance(event, WorkspaceCloning) and event.url == url and event.workspace is not None:
        return event.workspace
    if isinstance(event, ErrorOccurred) and event.url == url:
        return event
    return None


def _list_merges(snapshot: Snapshot) -> tuple[TaskMerged, ...] | None:
    """The merges ``snapshot``'s transcript logged, oldest first; none when it couldn't be
    read."""
    if snapshot.transcript_unread:
        return None
    return tuple(
        envelope.payload
        for envelope in snapshot.transcript
        if isinstance(envelope.payload, TaskMerged)
    )


def _change_tasks(
    tasks: tuple[TaskState, ...], event: TasksChanged | TaskChanged
) -> tuple[TaskState, ...]:
    """``tasks`` as ``event`` changes them: the whole list, or one task in place of the one of
    its id."""
    if isinstance(event, TasksChanged):
        return event.tasks
    return tuple(event.task if task.id == event.task.id else task for task in tasks)
