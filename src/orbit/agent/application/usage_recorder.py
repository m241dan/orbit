import asyncio
from collections.abc import Callable
from contextlib import suppress
from datetime import timedelta

from orbit.agent.application.failures import outcome
from orbit.agent.application.keeper import Clock
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import LaunchPlan, Publish, StoreFailed, UsageLedger
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.usage_totals import NO_ROLE, SpendFill, UsageRow, keep_counted_fields
from orbit.execution import ignore_change
from orbit.protocol import Usage

CLOSE_WRITES_FOR = timedelta(seconds=5)

Pending = UsageRow | SpendFill


class UsageRecorder:
    """A row that can't be written halts the session and is kept, with those after it, to be
    written when the halt is retried; nothing is written while it's halted."""

    write = FailedWrite.USAGE

    def __init__(self, ledger: UsageLedger, halt: Halting, publish: Publish, clock: Clock) -> None:
        self._ledger = ledger
        self._halt = halt
        self._clock = clock
        self._pending: list[Pending] = []
        self._writer = Background("usage", publish)
        self._writing = asyncio.Lock()
        self.recorded: Callable[[UsageRow], None] = ignore_change

    def record(
        self, workspace_id: str, session_id: str, launch: LaunchPlan | None, usage: Usage
    ) -> None:
        row = UsageRow(
            workspace_id,
            session_id,
            NO_ROLE if launch is None else launch.agent.role,
            None if launch is None else launch.settings.model,
            keep_counted_fields(usage),
            self._clock(),
        )
        self._add(row)

    def fill(self, workspace_id: str, session_id: str, spent: Usage) -> None:
        """Record, after the rows before it, what ``spent``, the spend of the session just opened,
        holds beyond the rows of that session: the turns a recorder closed before writing."""
        self._add(SpendFill(workspace_id, session_id, spent))

    def _add(self, pending: Pending) -> None:
        self._pending.append(pending)
        self._writer.start(self._write_pending(self._ledger))

    async def _write_pending(self, ledger: UsageLedger) -> None:
        async with self._writing:
            await written(self._halt, self.write, lambda: self._write(ledger))

    async def retry(self) -> StoreFailed | None:
        """Write the rows not yet written, though the session is halted, as resuming does;
        returns the error when one fails."""
        async with self._writing:
            return await self._write(self._ledger)

    async def _write(self, ledger: UsageLedger) -> StoreFailed | None:
        while self._pending:
            row = await outcome(_write_one(ledger, self._pending[0]))
            if isinstance(row, StoreFailed):
                return row
            self._pending.pop(0)
            if row is not None:
                self.recorded(row)
        return None

    async def close(self) -> None:
        """Write the rows not yet written, unless the session is halted, waiting at most
        :data:`CLOSE_WRITES_FOR`, then stop writing. Those left unwritten are counted in the
        session's saved spend, and :meth:`fill` records them when the session next opens."""
        with suppress(TimeoutError):
            async with asyncio.timeout(CLOSE_WRITES_FOR.total_seconds()):
                await self._write_pending(self._ledger)
        await self._writer.close()


async def _write_one(ledger: UsageLedger, pending: Pending) -> UsageRow | None:
    if isinstance(pending, SpendFill):
        return await ledger.fill_spend(pending)
    await ledger.record(pending)
    return pending
