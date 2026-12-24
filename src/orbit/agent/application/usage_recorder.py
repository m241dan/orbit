import asyncio
from collections.abc import Callable

from orbit.agent.application.failures import outcome
from orbit.agent.application.keeper import Clock
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import LaunchPlan, Publish, StoreFailed, UsageLedger
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.usage_totals import NO_ROLE, UsageRow, keep_counted_fields
from orbit.protocol import Usage


def _ignore_recorded(row: UsageRow) -> None: ...


class UsageRecorder:
    """A row that can't be written halts the session and is kept, with those after it, to be
    written when the halt is retried; nothing is written while it's halted."""

    write = FailedWrite.USAGE

    def __init__(self, ledger: UsageLedger, halt: Halting, publish: Publish, clock: Clock) -> None:
        self._ledger = ledger
        self._halt = halt
        self._clock = clock
        self._pending: list[UsageRow] = []
        self._writer = Background("usage", publish)
        self._writing = asyncio.Lock()
        self.recorded: Callable[[UsageRow], None] = _ignore_recorded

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
        self._pending.append(row)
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
            error = await outcome(ledger.record(self._pending[0]))
            if isinstance(error, StoreFailed):
                return error
            self.recorded(self._pending.pop(0))
        return None

    async def close(self) -> None:
        """Stop writing; the rows not yet written are left unwritten, their cost still counted
        in the session's spend."""
        await self._writer.close()
