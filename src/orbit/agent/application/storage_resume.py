from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from orbit.agent.application.keeper import Contents
from orbit.agent.application.ports import StoreFailed
from orbit.agent.application.storage_halt import RetriedWrite, StorageHalt, WriteFailure
from orbit.agent.domain.storage_halt import FailedWrite, SeqSpan
from orbit.protocol import Event, LogGap


class Records(Protocol):
    def retried(self, contents: Callable[[], Contents]) -> RetriedWrite: ...


class ResumedLog(Protocol):
    async def resume_log(self) -> list[SeqSpan] | StoreFailed: ...

    async def put(self, item: Event) -> None: ...


class Lifted(Protocol):
    async def lifted(self) -> None: ...


@dataclass(frozen=True)
class ResumeParts:
    keeper: Records
    contents: Callable[[], Contents]
    saves: Sequence[RetriedWrite]
    log: ResumedLog
    turns: Lifted
    kick: Callable[[], None]
    closing: Callable[[], bool]


async def retried(writes: Sequence[RetriedWrite]) -> WriteFailure | None:
    """Retry ``writes`` in order, stopping at the first that fails; returns that write and its
    error, if one did."""
    for each in writes:
        error = await each.retry()
        if error is not None:
            return WriteFailure(each.write, error)
    return None


class StorageResume:
    def __init__(self, halt: StorageHalt, parts: ResumeParts) -> None:
        self._halt = halt
        self._parts = parts

    async def retry(self) -> WriteFailure | None:
        """Retry the session record's write, then the other saves, then appending to the event log,
        stopping at the first that fails; returns that write and its error, if one did."""
        record = self._parts.keeper.retried(self._parts.contents)
        saves = await retried((record, *self._parts.saves))
        return saves or await self._resume_log()

    async def _resume_log(self) -> WriteFailure | None:
        resumed = await self._parts.log.resume_log()
        if isinstance(resumed, StoreFailed):
            return WriteFailure(FailedWrite.EVENT_LOG, resumed)
        for first, last in resumed:
            await self._parts.log.put(LogGap(first_seq=first, last_seq=last))
        return None

    async def resume(self) -> None:
        """Lift the halt, if the writes that failed now work, then start what waited; raises
        :class:`Refused` while the halt is kept. Closing meanwhile, nothing is started."""
        await self._halt.resume()
        if not self._halt.halted and not self._parts.closing():
            await self._parts.turns.lifted()
            self._parts.kick()
