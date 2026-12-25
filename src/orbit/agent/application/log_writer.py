import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from orbit.agent.application.failures import ReportedOnce, outcome, unexpected
from orbit.agent.application.ports import EventLog, Fallback, Publish, StoreFailed
from orbit.agent.domain.refusals import stopped_on
from orbit.agent.domain.replay import (
    LogBounds,
    LogPage,
    PagedRole,
    PageLimit,
    find_paged_role,
    in_order,
    join_page,
    join_paged_roles,
    keep_newest,
    pending_bounds,
    select_paged_role_events,
    shown,
)
from orbit.agent.domain.storage import trim_target
from orbit.agent.domain.storage_halt import SeqSpan, lost_spans
from orbit.protocol import SAVE_FAILED, EventEnvelope


def _by_session(queued: Sequence[tuple[str, EventEnvelope]]) -> dict[str, list[EventEnvelope]]:
    sessions: dict[str, list[EventEnvelope]] = {}
    for session_id, envelope in queued:
        sessions.setdefault(session_id, []).append(envelope)
    return sessions


Queued = list[tuple[str, EventEnvelope]]


def _without(queued: Queued, session_id: str) -> Queued:
    return [(session, envelope) for session, envelope in queued if session != session_id]


Failed = Callable[[StoreFailed], None]


@dataclass(frozen=True)
class Overflow:
    fallback: Fallback
    failed: Failed


class LogWriter:
    """Writes the envelopes added here to ``log`` in a task of its own, in the order they were
    added; adding never waits for the log. A failed append or reservation, an unexpected error in a
    write, or :meth:`stop` sends what isn't appended, and every envelope added after, to the
    ``overflow``'s fallback, telling its ``failed`` of the failure, until :meth:`resume`."""

    def __init__(
        self, log: EventLog, publish: Publish, log_bytes: int = 0, *, overflow: Overflow
    ) -> None:
        self._log = log
        self._log_bytes = log_bytes
        self._fallback = overflow.fallback
        self._failed = overflow.failed
        self._trims = ReportedOnce(publish, SAVE_FAILED)
        self._forgets = ReportedOnce(publish, SAVE_FAILED)
        self._queued: Queued = []
        self._forgetting: list[str] = []
        self._forgets_to_retry: list[str] = []
        self._writing: Queued = []
        self._diverted: Queued = []
        self._fallback_files: dict[str, str | None] = {}
        self._seq_to_reserve = 0
        self._seq_reserved = 0
        self._seqs_in_fallback: set[int] = set()
        self._seqs_lost: set[int] = set()
        self._fallback_write_lock = asyncio.Lock()
        self._batch_append_lock = asyncio.Lock()
        self._stopped = False
        self._ready = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._closing = False
        self._closed = False

    def add(self, session_id: str, envelope: EventEnvelope) -> None:
        """Queue ``envelope``, of the session ``session_id``, to be written; once the writer is
        closed, nothing more is written."""
        if self._closed:
            return
        self._queued.append((session_id, envelope))
        self._wake()

    def forget(self, session_id: str) -> None:
        """Have the events of the session ``session_id`` deleted from the log once those added so
        far are written; once the writer is closed, nothing more is deleted."""
        if self._closed:
            return
        self._forgetting.append(session_id)
        self._wake()

    def reserve(self, seq: int) -> None:
        """Have the log reserve every ``seq`` up to ``seq`` once what's added so far is written;
        once the writer is closed, nothing more is reserved."""
        if self._closed:
            return
        self._seq_to_reserve = max(self._seq_to_reserve, seq)
        self._wake()

    def _wake(self) -> None:
        self._ready.set()
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def read_recent_events(self, session_id: str, limit: PageLimit) -> list[EventEnvelope]:
        """The last events of the session ``session_id`` that frontends show, as many as fit
        ``limit``, oldest first, logged or still to be written, each once. Raises
        :class:`ReadFailed` when the log can't be read."""
        logged, unwritten = await self._read_around(
            session_id, lambda: self._log.read_recent_events(session_id, limit)
        )
        return keep_newest(in_order(shown([*logged, *unwritten])), limit)

    async def read_role(self, session_id: str, role: str) -> PagedRole:
        """The role ``role`` of the session ``session_id``, counting what's still to be written.
        Raises :class:`ReadFailed` when the log can't be read."""
        logged, unwritten = await self._read_around(
            session_id, lambda: self._log.read_role(session_id, role)
        )
        return join_paged_roles(logged, find_paged_role(unwritten, role))

    async def read_events_before(
        self, session_id: str, before_seq: int, limit: PageLimit, role: PagedRole | None = None
    ) -> LogPage:
        """The page of the last shown events within ``limit`` of the session ``session_id`` before
        ``before_seq``, only the ``role``'s when one is given, logged or still to be written, each
        once. Raises :class:`ReadFailed` when the log can't be read."""
        logged, unwritten = await self._read_around(
            session_id, lambda: self._log.read_events_before(session_id, before_seq, limit, role)
        )
        wanted = unwritten if role is None else select_paged_role_events(unwritten, role)
        return join_page(logged, wanted, before_seq, limit)

    async def read_events_after(self, session_id: str, after_seq: int) -> list[EventEnvelope]:
        """The events of the session ``session_id`` after ``after_seq``, oldest first, logged or
        still to be written, each once. Raises :class:`ReadFailed` when the log can't be read."""
        logged, unwritten = await self._read_around(
            session_id, lambda: self._log.read_events_after(session_id, after_seq)
        )
        return [
            envelope for envelope in in_order([*logged, *unwritten]) if envelope.seq > after_seq
        ]

    async def read_log_bounds(self, session_id: str, since: int) -> LogBounds:
        """Where the log of the session ``session_id`` stands for a frontend that saw the events up
        to ``since``, counting those still to be written as logged. Raises :class:`ReadFailed` when
        the log can't be read."""
        logged, pending = await self._read_around_all(
            lambda: self._log.read_log_bounds(session_id, since)
        )
        return pending_bounds(logged, session_id, since, pending)

    async def _read_around[T](
        self, session_id: str, read: Callable[[], Awaitable[T]]
    ) -> tuple[T, list[EventEnvelope]]:
        logged, pending = await self._read_around_all(read)
        return logged, [envelope for session, envelope in pending if session == session_id]

    async def _read_around_all[T](self, read: Callable[[], Awaitable[T]]) -> tuple[T, Queued]:
        before = self._pending()
        logged = await read()
        return logged, [*before, *self._pending()]

    async def is_trimmed(self, session_id: str) -> bool:
        """Whether events of the session ``session_id`` were trimmed from the log. Raises
        :class:`ReadFailed` when that can't be read."""
        return await self._log.is_trimmed(session_id)

    def _unwritten(self, session_id: str) -> list[EventEnvelope]:
        return [envelope for session, envelope in self._pending() if session == session_id]

    def _pending(self) -> Queued:
        return [*self._diverted, *self._writing, *self._queued]

    async def stop(self, session_id: str) -> tuple[list[EventEnvelope], str | None]:
        """Stop appending: once the append in progress is done, what isn't appended goes to the
        fallback. Returns every envelope sent there so far, by ``seq``, and the fallback file of the
        session ``session_id``, ``None`` when it couldn't be written."""
        self._stopped = True
        async with self._batch_append_lock:
            queued, self._queued = self._queued, []
            await self._divert(queued)
        if session_id not in self._fallback_files:
            async with self._fallback_write_lock:
                self._fallback_files[session_id] = await self._to_fallback(session_id, [])
        return in_order([envelope for _, envelope in self._diverted]), self._fallback_files[
            session_id
        ]

    async def resume(self) -> list[SeqSpan] | StoreFailed:
        """Append what the fallback took, then what's queued, and carry on appending, returning the
        spans of the envelopes no fallback took, which are lost. Returns the error when an append
        fails, and stays stopped, as it does when cancelled."""
        if not self._stopped:
            return []
        async with self._fallback_write_lock:
            queued, self._queued = self._queued, []
            parked = [(s, e) for s, e in self._diverted if e.seq in self._seqs_in_fallback]
            error = await self._append_taken(parked, queued)
            if error is not None:
                return error
            seqs = [envelope.seq for _, envelope in [*self._diverted, *queued]]
            spans = lost_spans(self._seqs_lost, seqs)
            await self._settle()
        return spans

    def _release(self) -> None:
        held, self._forgets_to_retry = self._forgets_to_retry, []
        if held:
            self._forgetting[:0] = held
            self._wake()

    async def _append_taken(self, parked: Queued, queued: Queued) -> StoreFailed | None:
        try:
            error = await self._append_whole([*parked, *queued])
        except BaseException:
            self._put_back(queued)
            raise
        if error is not None:
            self._put_back(queued)
        return error

    def _put_back(self, queued: Queued) -> None:
        self._queued[:0] = queued
        self._ready.set()

    async def _append_whole(self, queued: Queued) -> StoreFailed | None:
        for session_id, envelopes in _by_session(queued).items():
            error = await outcome(self._log.append(session_id, in_order(envelopes)))
            if isinstance(error, StoreFailed):
                return error
        return None

    async def _settle(self) -> None:
        for session_id in self._fallback_files:
            await self._fallback.remove(session_id)
        settled = self._seqs_in_fallback | self._seqs_lost
        self._diverted = [(s, e) for s, e in self._diverted if e.seq not in settled]
        self._fallback_files, self._seqs_in_fallback, self._seqs_lost = {}, set(), set()
        self._stopped = False
        self._release()
        self._ready.set()

    async def close(self) -> None:
        """Write what's queued, then stop the writer; cancelled, it stops at once, an append in
        progress written whole or not at all."""
        self._closing = True
        self._ready.set()
        try:
            if self._task is not None:
                await self._task
        finally:
            self._closed = True

    async def _run(self) -> None:
        while not self._closing or self._queued or self._forgetting or self._unreserved:
            await self._ready.wait()
            self._ready.clear()
            try:
                await self._write()
            except Exception as exc:
                await self._crashed(exc)

    async def _crashed(self, exc: Exception) -> None:
        writing, self._writing = self._writing, []
        message = stopped_on("The event log writer", exc)
        self._halt(StoreFailed(unexpected(message, exc)))
        await self._divert(writing)

    def _halt(self, error: StoreFailed) -> None:
        self._stopped = True
        self._failed(error)

    @property
    def _unreserved(self) -> bool:
        return self._seq_to_reserve > self._seq_reserved and not self._stopped

    async def _write(self) -> None:
        self._writing, self._queued = self._queued, []
        forgetting, self._forgetting = self._forgetting, []
        try:
            await self._write_taken()
        except BaseException:
            self._forget_later(forgetting)
            raise
        self._writing = []
        await self._forget_each(forgetting)
        await self._reserve()

    async def _write_taken(self) -> None:
        if self._stopped:
            await self._divert(self._writing)
            return
        async with self._batch_append_lock:
            await self._append(self._writing)

    def _forget_later(self, forgetting: list[str]) -> None:
        self._forgetting[:0] = forgetting
        self._ready.set()

    async def _reserve(self) -> None:
        if not self._unreserved:
            return
        seq = self._seq_to_reserve
        error = await outcome(self._log.reserve(seq))
        if isinstance(error, StoreFailed):
            self._halt(error)
            return
        self._seq_reserved = max(self._seq_reserved, seq)

    async def _forget_each(self, forgetting: list[str]) -> None:
        for done, session_id in enumerate(forgetting):
            try:
                await self._forget(session_id)
            except BaseException:
                self._forgets_to_retry.append(session_id)
                self._forget_later(forgetting[done + 1 :])
                raise

    async def _forget(self, session_id: str) -> None:
        async with self._fallback_write_lock:
            if self._stopped:
                await self._drop(session_id)
                if isinstance(await outcome(self._log.forget(session_id)), StoreFailed):
                    self._forgets_to_retry.append(session_id)
                return
        await self._forgets.attempt(self._log.forget(session_id))

    async def _drop(self, session_id: str) -> None:
        dropped = {envelope.seq for envelope in self._unwritten(session_id)}
        self._diverted = _without(self._diverted, session_id)
        self._queued = _without(self._queued, session_id)
        self._seqs_in_fallback -= dropped
        self._seqs_lost -= dropped
        self._fallback_files.pop(session_id, None)
        await self._fallback.remove(session_id)

    async def _append(self, queued: Queued) -> None:
        sessions = list(_by_session(queued).items())
        for done, (session_id, envelopes) in enumerate(sessions):
            if self._stopped or not await self._appended(session_id, envelopes):
                await self._divert([(s, e) for s, rest in sessions[done:] for e in rest])
                return

    async def _appended(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> bool:
        error = await outcome(self._log.append(session_id, envelopes))
        if isinstance(error, StoreFailed):
            self._halt(error)
            return False
        self._writing = _without(self._writing, session_id)
        if self._log_bytes and not self._stopped:
            limit = self._log_bytes
            await self._trims.attempt(self._log.trim(session_id, limit, trim_target(limit)))
        return True

    async def _divert(self, queued: Queued) -> None:
        self._diverted += queued
        async with self._fallback_write_lock:
            if not self._stopped:
                self._requeue(queued)
                return
            for session_id, envelopes in _by_session(queued).items():
                place = await self._to_fallback(session_id, envelopes)
                self._fallback_files[session_id] = place
                taken = self._seqs_lost if place is None else self._seqs_in_fallback
                taken.update(envelope.seq for envelope in envelopes)

    def _requeue(self, queued: Queued) -> None:
        seqs = {envelope.seq for _, envelope in queued}
        self._diverted = [(s, e) for s, e in self._diverted if e.seq not in seqs]
        self._queued[:0] = queued
        self._ready.set()

    async def _to_fallback(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> str | None:
        return await self._fallback.write(session_id, envelopes)
