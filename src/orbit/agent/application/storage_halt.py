from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import Publish, StorageFailed, StoreFailed
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.storage_halt import (
    FailedWrite,
    StorageErrorKind,
    StorageFault,
    halting_message,
    seq_span,
    storage_halt_explanation,
)
from orbit.protocol import STORAGE_FAILED, ErrorOccurred, EventEnvelope

UNKNOWN_DATABASE = "the store's database"

Divert = Callable[[], Awaitable[tuple[Sequence[EventEnvelope], str | None]]]
"""Stops appending events to the log, sending them to the fallback instead; returns those sent there
so far and the open session's fallback file, or ``None`` when none could be written."""


@dataclass(frozen=True)
class WriteFailure:
    write: FailedWrite
    error: StoreFailed


Retry = Callable[[], Awaitable[WriteFailure | None]]
"""Retries the writes to the store a halt stopped, appending to the log again once they work;
returns the write that failed and its error, if one did."""


class Halting(Protocol):
    @property
    def halted(self) -> bool: ...

    def fail(self, write: FailedWrite, error: StoreFailed) -> None: ...

    def check(self) -> None:
        """Raise :class:`Refused` while the session is halted."""
        ...


Attempt = Callable[[], Awaitable[StoreFailed | None]]


class RetriedWrite(Protocol):
    @property
    def write(self) -> FailedWrite: ...

    async def retry(self) -> StoreFailed | None:
        """Make the write even though the session is halted; returns the error when it fails."""
        ...


async def written(halt: Halting, write: FailedWrite, attempt: Attempt) -> None:
    if halt.halted:
        return
    error = await attempt()
    if error is not None:
        halt.fail(write, error)


@dataclass(frozen=True)
class HaltHooks:
    divert: Divert
    stop_work: Callable[[], Awaitable[None]]
    retry: Retry


def fault_of(write: FailedWrite, error: StoreFailed) -> StorageFault:
    if isinstance(error, StorageFailed):
        return StorageFault(write, error.database, error.error, error.kind)
    return StorageFault(write, UNKNOWN_DATABASE, str(error), StorageErrorKind.UNKNOWN)


class StorageHalt:
    """From the first failed write on, the session is :attr:`halted`, and in the background the
    events not yet logged are diverted, the halt is published and the work running is stopped. Later
    failures change nothing until :meth:`resume` lifts the halt."""

    def __init__(self, publish: Publish, hooks: HaltHooks) -> None:
        self._publish = publish
        self._divert = hooks.divert
        self._stop_work = hooks.stop_work
        self._retry = hooks.retry
        self._fault: StorageFault | None = None
        self._explanation: str | None = None
        self._halting = False
        self._resuming = False
        self._failures_while_lifted: list[WriteFailure] | None = None
        self._background = Background("storage halt", publish)

    @property
    def halted(self) -> bool:
        return self._fault is not None

    @property
    def message(self) -> str | None:
        """Why the session halted, and how to resume: a short note until the explanation is made."""
        return None if self._fault is None else self._message(self._fault)

    def _message(self, fault: StorageFault) -> str:
        return self._explanation or halting_message(fault.write)

    def fail(self, write: FailedWrite, error: StoreFailed) -> None:
        """Halt the session because ``write`` failed with ``error``, unless it's halted already;
        once closed, only mark it halted. A failure while :meth:`resume` lifts the halt halts the
        session again once it's lifted."""
        if self._fault is not None:
            if self._failures_while_lifted is not None:
                self._failures_while_lifted.append(WriteFailure(write, error))
            return
        self._fault = fault_of(write, error)
        self._halting = self._background.start(self._halt(self._fault))

    def log_failed(self, error: StoreFailed) -> None:
        self.fail(FailedWrite.EVENT_LOG, error)

    def check(self) -> None:
        """Raise :class:`Refused` while the session is halted."""
        if self.message is not None:
            raise Refused(STORAGE_FAILED, self.message)

    async def resume(self) -> None:
        """Retry the writes that failed and lift the halt once they work; does nothing while the
        session isn't halted. While halting or another resume is under way, or a write still fails,
        raises :class:`Refused`, the halt kept and explained afresh. A write failing once the
        retried ones worked halts the session again."""
        if self._fault is None:
            return
        if self._under_way:
            raise Refused(STORAGE_FAILED, self._message(self._fault))
        self._resuming = True
        try:
            failed = await self._lift()
        finally:
            self._resuming = False
        self._fault, self._explanation = None, None
        if failed:
            self.fail(failed[0].write, failed[0].error)

    async def _lift(self) -> list[WriteFailure]:
        self._failures_while_lifted = []
        try:
            failure = await self._retry()
        finally:
            failed, self._failures_while_lifted = self._failures_while_lifted, None
        if failure is not None:
            fault = fault_of(failure.write, failure.error)
            raise Refused(STORAGE_FAILED, await self._explain(fault))
        return failed

    @property
    def _under_way(self) -> bool:
        return self._halting or self._resuming

    async def close(self) -> None:
        """Stop halting, if it's under way; a failure from now on only marks the session halted."""
        await self._background.close()

    async def _halt(self, fault: StorageFault) -> None:
        try:
            explanation = await self._explain(fault)
            await self._publish(ErrorOccurred(code=STORAGE_FAILED, message=explanation))
            await self._stop_work()
        finally:
            self._halting = False

    async def _explain(self, fault: StorageFault) -> str:
        self._fault = fault
        unsaved, written_to = await self._divert()
        span = seq_span(envelope.seq for envelope in unsaved)
        self._explanation = storage_halt_explanation(fault, span, written_to)
        return self._explanation
