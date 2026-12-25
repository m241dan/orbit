from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from orbit.agent.application.content_trace import FindAgent, find_no_agent, record_event
from orbit.agent.application.log_writer import LogWriter, Overflow
from orbit.agent.application.ports import EventLog, ReadFailed, StoreFailed
from orbit.agent.domain.replay import LogPage, PagedRole, PageLimit, can_replay
from orbit.agent.domain.storage import StorageSettings, cut_fields
from orbit.agent.domain.storage_halt import SeqSpan
from orbit.execution import ignore_change
from orbit.protocol import (
    CONNECTION_EVENTS,
    CONTROL_PLANE_EVENTS,
    INTERNAL,
    SESSIONLESS_EVENTS,
    ErrorOccurred,
    Event,
    EventEnvelope,
    PairChanged,
    Snapshot,
)
from orbit.tracing import NoTelemetry, Telemetry

MAX_TRANSCRIPT_EVENTS = 500
MAX_HISTORY_PAGE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Transcript:
    events: tuple[EventEnvelope, ...] = ()
    error: ErrorOccurred | None = None

    @property
    def unread(self) -> str:
        return "" if self.error is None else self.error.message


@dataclass(frozen=True)
class PairsRead:
    pairs: tuple[PairChanged, ...] = ()
    error: ErrorOccurred | None = None


type HistoryEnd = Literal["more", "start", "trimmed"]


@dataclass(frozen=True)
class HistoryRead:
    events: tuple[EventEnvelope, ...] = ()
    end: HistoryEnd = "start"


@dataclass(frozen=True)
class Shown:
    snapshot: Snapshot
    error: ErrorOccurred | None = None
    pairs_error: ErrorOccurred | None = None

    async def publish(self, send: Callable[[Event], Awaitable[None]]) -> None:
        await send(self.snapshot)
        for error in (self.error, self.pairs_error):
            if error is not None:
                await send(error)


def _unread(error: ReadFailed) -> Transcript:
    message = f"The conversation's events couldn't be read, so none are shown: {error}"
    return Transcript(error=ErrorOccurred(code=INTERNAL, message=message))


_NO_TELEMETRY = NoTelemetry()


class EventSink(Protocol):
    async def put(self, item: Event) -> None: ...

    def put_nowait(self, item: Event) -> None: ...


SEQ_BLOCK = 100


class Seqs:
    """One count for every workspace's events, so no two share a ``seq``. Each block of
    :data:`SEQ_BLOCK` is reserved with ``reserve`` before any of it is stamped, so a log reopened
    counts on past it."""

    def __init__(self, last: int = 0, reserve: Callable[[int], None] = ignore_change) -> None:
        self.last = last
        self.reserved = last
        self._reserve = reserve

    def next(self) -> int:
        self.last += 1
        if self.last > self.reserved:
            self.reserved = self.last + SEQ_BLOCK - 1
            self._reserve(self.reserved)
        return self.last

    def catch_up(self, latest: int) -> None:
        self.last = max(self.last, latest)


class Outbox:
    """Each event put in is stamped then, delivered whole and, unless it answers one connection,
    written to the ``log`` in the background, cut. A failed append is told to the ``overflow``'s
    ``failed``; from then on, or once :meth:`stop_log` is called, the envelopes go to its fallback,
    until :meth:`resume_log` works."""

    def __init__(
        self,
        open_session: Callable[[], str],
        log: EventLog,
        storage: StorageSettings,
        overflow: Overflow,
    ) -> None:
        self._open = open_session
        self.workspace: str | None = None
        self.telemetry: Telemetry = _NO_TELEMETRY
        self.find_agent: FindAgent = find_no_agent
        self._cut_bytes = storage.tool_output_bytes
        self.seqs = Seqs(log.max_seq(), self.reserve)
        self._event_log = log
        self.deliver: Callable[[EventEnvelope], None] = ignore_change
        log_bytes = storage.session_log_bytes
        self._writer = LogWriter(log, self.put, log_bytes, overflow=overflow)

    def put_nowait(self, item: Event) -> None:
        self.deliver(self.stamp(item))

    async def put(self, item: Event) -> None:
        self.put_nowait(item)

    def stamp(
        self, item: Event, viewed: str | None = None, *, logged: bool = True
    ) -> EventEnvelope:
        """The ``item`` stamped now, logged and recorded unless not ``logged``, but not delivered;
        with ``viewed``, stamped as that session's and neither logged nor recorded, as it answers a
        connection viewing it."""
        seq = self.seqs.next()
        workspace, session = self._place(item, viewed)
        envelope = self.telemetry.carry(
            EventEnvelope(seq=seq, workspace=workspace, session=session, payload=item)
        )
        if viewed is not None or not logged:
            return envelope
        if session is not None:
            self._log(session, envelope)
        record_event(self.telemetry, envelope, self.find_agent)
        return envelope

    def reserve(self, seq: int) -> None:
        """Have the log reserve every ``seq`` up to ``seq`` once what's queued for it is written."""
        self._writer.reserve(seq)

    def _place(self, item: Event, viewed: str | None) -> tuple[str | None, str | None]:
        session = None if isinstance(item, SESSIONLESS_EVENTS) else viewed or self._open()
        workspace = None if isinstance(item, CONTROL_PLANE_EVENTS) else self.workspace
        return workspace, session

    @property
    def last_seq(self) -> int:
        return self.seqs.last

    async def catch_up(self) -> None:
        """Count on from the highest ``seq`` in the log now, as another orbit may have logged events
        since. Raises :class:`ReadFailed` when the log can't be read."""
        self.seqs.catch_up(await self._event_log.latest_seq())

    async def transcript(self, session_id: str) -> Transcript:
        """The session's last :data:`MAX_TRANSCRIPT_EVENTS` shown events, logged or still to be,
        or fewer when they pass :data:`MAX_HISTORY_PAGE_BYTES`, the newest always; none, with the
        error saying why, when the log can't be read."""
        limit = PageLimit(MAX_TRANSCRIPT_EVENTS, MAX_HISTORY_PAGE_BYTES)
        try:
            return Transcript(tuple(await self._writer.read_recent_events(session_id, limit)))
        except ReadFailed as error:
            return _unread(error)

    async def history(
        self, session_id: str, before_seq: int, limit: int, role: str | None = None
    ) -> HistoryRead:
        """Raises :class:`ReadFailed` when the log can't be read."""
        paged = None if role is None else await self._writer.read_role(session_id, role)
        page_limit = PageLimit(limit, MAX_HISTORY_PAGE_BYTES)
        page = await self._read_page(self._writer, session_id, before_seq, page_limit, paged)
        if page.more:
            return HistoryRead(page.events, "more")
        trimmed = await self._writer.is_trimmed(session_id)
        return HistoryRead(page.events, "trimmed" if trimmed else "start")

    @staticmethod
    async def _read_page(
        writer: LogWriter,
        session_id: str,
        before_seq: int,
        limit: PageLimit,
        role: PagedRole | None,
    ) -> LogPage:
        page = await writer.read_events_before(session_id, before_seq, limit, role)
        while not page.events and page.resume_seq is not None:
            page = await writer.read_events_before(session_id, page.resume_seq, limit, role)
        return page

    async def missed(self, session_id: str, since: int) -> tuple[EventEnvelope, ...] | None:
        """``None`` when a frontend that saw the events up to ``since`` can't catch up on those
        after it alone, or the log can't be read."""
        last = self.seqs.last
        try:
            if not await self._replayable(session_id, since, last):
                return None
            events = await self._writer.read_events_after(session_id, since)
        except ReadFailed:
            return None
        return tuple(e for e in events if e.seq <= last)

    async def _replayable(self, session_id: str, since: int, last: int) -> bool:
        return can_replay(since, last, await self._writer.read_log_bounds(session_id, since))

    def forget(self, session_id: str) -> None:
        """Have the session's events deleted from the log once those queued for it are written."""
        self._writer.forget(session_id)

    async def stop_log(self, session_id: str) -> tuple[list[EventEnvelope], str | None]:
        """Stop writing to the log, sending the envelopes to the fallback; returns those sent there
        so far, by ``seq``, and the session's fallback file, or ``None`` when it couldn't be
        written."""
        return await self._writer.stop(session_id)

    async def resume_log(self) -> list[SeqSpan] | StoreFailed:
        """Write to the log again, starting with what the fallback took; returns the spans of the
        envelopes lost, which reached neither, or the error when the log still fails."""
        return await self._writer.resume()

    async def close(self) -> None:
        """Write the envelopes still queued for the log and stop writing."""
        await self._writer.close()

    def _log(self, session_id: str, envelope: EventEnvelope) -> None:
        if not isinstance(envelope.payload, CONNECTION_EVENTS):
            payload = cut_fields(envelope.payload, self._cut_bytes)
            self._writer.add(session_id, envelope.model_copy(update={"payload": payload}))
