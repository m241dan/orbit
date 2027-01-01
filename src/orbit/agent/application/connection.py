import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol

from orbit.agent.application.handshake import Handshake, HandshakeParts
from orbit.agent.application.outbox import EventSink
from orbit.agent.domain.previous_version import (
    EventConversion,
    convert_for_previous_version,
    keep_event,
)
from orbit.agent.domain.task_briefs import shorten_tasks
from orbit.protocol import (
    CONNECTION_EVENTS,
    Attach,
    Command,
    CommandEnvelope,
    CommandRefused,
    Event,
    EventEnvelope,
    Hello,
    SessionRef,
)
from orbit.tracing import NoSpan, Span

MAX_QUEUED_EVENTS = 10_000

TOO_FAR_BEHIND = "too far behind"

Publish = Callable[[Event], Awaitable[None]]

Answer = Callable[[CommandEnvelope, "SessionConnection", Publish], Awaitable[None]]


class ConnectionDropped(Exception):
    pass


class Stamp(Protocol):
    """Stamp an event without publishing it, as the session ``viewed`` if given, and log it
    unless it's ``viewed`` or not ``logged``."""

    def __call__(
        self, item: Event, viewed: str | None = None, *, logged: bool = True
    ) -> EventEnvelope: ...


class Connections:
    def __init__(
        self, viewers_changed: Callable[[], None], open_session: Callable[[], str]
    ) -> None:
        self._open: set[SessionConnection] = set()
        self.viewers_changed = viewers_changed
        self._open_session = open_session
        self._ended = False

    def add(self, connection: SessionConnection) -> None:
        if self._ended:
            connection.end()
            return
        self._open.add(connection)

    def discard(self, connection: SessionConnection) -> None:
        self._open.discard(connection)

    def viewing(self, connection: SessionConnection) -> SessionRef | None:
        attached = connection.attached
        return None if attached is None or attached.id == self._open_session() else attached

    def viewed(self, *, joining: bool = False) -> Counter[str]:
        joined = _joiner() if joining else None
        return Counter(self.viewed_by(c) for c in self._open if c.greeted or c is joined)

    def others_viewing(self, session_id: str) -> int:
        asker = _asker()
        viewers = (c for c in self._open if c.greeted and c is not asker)
        return sum(1 for c in viewers if self.viewed_by(c) == session_id)

    def others_attached(self, session_id: str) -> list[SessionConnection]:
        asker = _asker()
        others = (c for c in self._open if c.greeted and c is not asker)
        return [c for c in others if c.attached_id == session_id]

    def others_view(self) -> list[str]:
        asker = _asker()
        return sorted({self.viewed_by(c) for c in self._open if c is not asker})

    @property
    def welcomed(self) -> int:
        return sum(c.handshake.welcomed for c in tuple(self._open))

    def watching(self, stream: str) -> list[SessionConnection]:
        return [c for c in self._open if stream in c.streams]

    def attached(self, session_id: str) -> list[SessionConnection]:
        return [c for c in self._open if c.attached_id == session_id]

    def renamed(self, session: SessionRef) -> None:
        for connection in self.attached(session.id):
            connection.attach(session)

    def activate(self, left: SessionRef | None) -> None:
        asker = _asker()
        for connection in tuple(self._open):
            if connection is asker:
                connection.attach(None)
            elif left is not None and self.viewing(connection) is None:
                connection.attach(left)

    def viewed_by(self, connection: SessionConnection) -> str:
        viewing = self.viewing(connection)
        return self._open_session() if viewing is None else viewing.id

    def deliver(self, envelope: EventEnvelope) -> None:
        asker = _asker()
        if asker is not None and _answers_one(envelope):
            asker.receive(envelope)
            return
        for connection in tuple(self._open):
            if connection.listening and self._sees(connection, envelope.session):
                connection.deliver(envelope)

    def broadcast(self, envelope: EventEnvelope) -> None:
        for connection in tuple(self._open):
            if connection.listening:
                connection.deliver(envelope)

    def announce(self, envelope: EventEnvelope) -> None:
        for connection in tuple(self._open):
            if connection.listening:
                connection.deliver(envelope)
            elif connection.handshake.welcomed and connection.workspace is None:
                connection.receive(envelope)

    def _sees(self, connection: SessionConnection, session: str | None) -> bool:
        return session is None or self.viewed_by(connection) == session

    def end(self) -> None:
        """End every connection's stream once what it has queued is read, and that of any added
        later at once."""
        self._ended = True
        for connection in tuple(self._open):
            connection.end()


_answering: ContextVar[tuple[SessionConnection, object] | None] = ContextVar(
    "answering", default=None
)


def _asker() -> SessionConnection | None:
    answering = _answering.get()
    if answering is None or answering[1] is not asyncio.current_task():
        return None
    return answering[0]


def _joiner() -> SessionConnection | None:
    asker = _asker()
    return asker if asker is not None and asker.workspace is not None else None


_to_everyone: ContextVar[bool] = ContextVar("to_everyone", default=False)


def _answers_one(envelope: EventEnvelope) -> bool:
    return isinstance(envelope.payload, CONNECTION_EVENTS) and not _to_everyone.get()


@contextmanager
def to_everyone() -> Iterator[None]:
    """Have the events published within reach every connection viewing their session, the
    ``CONNECTION_EVENTS`` too, even while a connection's command is answered."""
    token = _to_everyone.set(True)
    try:
        yield
    finally:
        _to_everyone.reset(token)


@dataclass(frozen=True)
class Place:
    events: EventSink
    stamp: Stamp
    connections: Connections


@dataclass(frozen=True)
class ConnectionParts:
    handshake: HandshakeParts
    place: Place
    answer: Answer
    convert: EventConversion = keep_event


class SessionConnection:
    """A frontend's connection to the control plane, from ``parts``. Its stream holds at most
    :data:`MAX_QUEUED_EVENTS` events unread; one more closes the connection as
    :data:`TOO_FAR_BEHIND`, and the session and its other connections carry on."""

    def __init__(self, parts: ConnectionParts) -> None:
        self._answer = parts.answer
        self._convert = parts.convert
        self._place = parts.place
        self._handshake = Handshake(parts.handshake, self._greet, self.receive)
        self._queue: asyncio.Queue[EventEnvelope] = asyncio.Queue(MAX_QUEUED_EVENTS)
        self._dropped: ConnectionDropped | None = None
        self._ended = False
        self.attached: SessionRef | None = None
        self.workspace: str | None = None
        self.streams: frozenset[str] = frozenset()
        self.trace: Span = NoSpan("connection")
        self._place.connections.add(self)

    def move(self, place: Place) -> None:
        self._place.connections.discard(self)
        self._place = place
        self.attached = None
        place.connections.add(self)

    @property
    def handshake(self) -> Handshake:
        return self._handshake

    @property
    def viewing(self) -> SessionRef | None:
        return self._place.connections.viewing(self)

    @property
    def viewed_id(self) -> str | None:
        return None if self.workspace is None else self.viewed_session_id

    @property
    def viewed_session_id(self) -> str:
        return self._place.connections.viewed_by(self)

    @property
    def attached_id(self) -> str | None:
        return None if self.attached is None else self.attached.id

    def attach(self, session: SessionRef | None) -> None:
        self.attached = session

    @property
    def greeted(self) -> bool:
        """Whether all that follows this connection's first ``Attach`` was published."""
        return self._handshake.greeted

    @property
    def listening(self) -> bool:
        return self._handshake.listening and not self._ended

    async def send(self, envelope: CommandEnvelope) -> None:
        """Have the session handle the command in ``envelope`` and publish its outcome; nothing is
        handled once the stream has ended, and an incompatible ``Hello``'s refusal ends it."""
        if self._ended:
            return
        token = _answering.set((self, asyncio.current_task()))
        try:
            await self._answer(envelope, self, self._outcome_publisher(envelope.payload))
        finally:
            _answering.reset(token)
        if self._handshake.ended:
            self.end()
        elif isinstance(envelope.payload, Attach):
            self._place.connections.viewers_changed()

    def _outcome_publisher(self, command: Command) -> Publish:
        if isinstance(command, Attach) and self.workspace is None:
            return self._greet
        return self._publisher(isinstance(command, Hello))

    async def refuse(self, command_id: str, code: str, message: str) -> None:
        if self._ended:
            return
        refused = CommandRefused(command_id=command_id, code=code, message=message)
        await self._publisher(private=False)(refused)

    def _publisher(self, private: bool) -> Publish:
        async def publish(event: Event) -> None:
            if private or self.workspace is None or self.viewing is not None:
                await self.publish_here(event)
            else:
                await self._place.events.put(event)

        return publish

    async def publish_here(self, event: Event) -> None:
        viewing = self.viewing
        self.receive(self._place.stamp(event, None if viewing is None else viewing.id))

    async def _greet(self, event: Event) -> None:
        self.receive(self._place.stamp(event, logged=False))

    def deliver(self, envelope: EventEnvelope) -> None:
        """Queue ``envelope``, a live event of the session, for a listening connection's stream,
        or have the handshake hold it while the frontend is being caught up."""
        if self._queue.qsize() + self._handshake.held >= MAX_QUEUED_EVENTS:
            self._drop()
            return
        self._handshake.deliver(envelope)

    def tell(self, envelope: EventEnvelope) -> None:
        if self.listening:
            self.deliver(envelope)
        else:
            self.receive(envelope)

    def receive(self, envelope: EventEnvelope) -> None:
        if self._ended:
            return
        if self._handshake.brief_tasks:
            envelope = envelope.__replace__(payload=shorten_tasks(envelope.payload))
        if self._handshake.is_on_previous_version:
            payload = convert_for_previous_version(envelope.payload, self._convert)
            envelope = envelope.__replace__(payload=payload)
        try:
            self._queue.put_nowait(envelope)
        except asyncio.QueueFull:
            self._drop()

    def _drop(self) -> None:
        self._dropped = ConnectionDropped(TOO_FAR_BEHIND)
        self._finish(immediate=True)

    async def events(self) -> AsyncIterator[EventEnvelope]:
        """The events reaching this connection, ending once it's closed, or failing with
        :class:`ConnectionDropped` once it falls too far behind."""
        while True:
            try:
                envelope = await self._queue.get()
            except asyncio.QueueShutDown:
                if self._dropped is not None:
                    raise self._dropped from None
                return
            yield envelope

    def end(self) -> None:
        """End the stream once what it has queued is read."""
        self._finish(immediate=False)

    async def close(self) -> None:
        """End this connection and its stream; the session and its other connections carry on."""
        self._finish(immediate=True)
        self._place.connections.viewers_changed()

    def _finish(self, immediate: bool) -> None:
        self._ended = True
        self._place.connections.discard(self)
        self._queue.shutdown(immediate)
