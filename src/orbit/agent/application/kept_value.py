import asyncio
from collections.abc import Awaitable, Callable

from orbit.agent.application.failures import outcome
from orbit.agent.application.ports import StoreFailed
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.domain.storage_halt import FailedWrite


class KeptValue[T]:
    """A value kept in the store through ``save``, one save at a time, each saving the value last
    asked for if it differs from the one saved. A failing save halts the session through ``halt``,
    and :meth:`retry` saves the value last asked for once it's resumed. Nothing is saved while it's
    halted, nor before :meth:`mark_saved` says what the store holds."""

    def __init__(self, write: FailedWrite, save: Callable[[T], Awaitable[None]], halt: Halting):
        self.write = write
        self._save = save
        self._halt = halt
        self._saved: T | None = None
        self._wanted: T | None = None
        self._saving = asyncio.Lock()

    @property
    def saved(self) -> T | None:
        """The value the store holds, or ``None`` when that isn't known."""
        return self._saved

    def mark_saved(self, value: T) -> None:
        self._saved = value

    def forget(self) -> None:
        """Forget the value saved; nothing is saved until :meth:`mark_saved` says it again."""
        self._saved = None

    async def save(self, value: T) -> None:
        self._wanted = value
        async with self._saving:
            await written(self._halt, self.write, self._write)

    async def retry(self) -> StoreFailed | None:
        """Save the value last asked for, if it changed, though the session is halted; returns the
        error when the save fails."""
        async with self._saving:
            return await self._write()

    async def _write(self) -> StoreFailed | None:
        wanted = self._wanted
        if wanted is None or self._saved is None or wanted == self._saved:
            return None
        error = await outcome(self._save(wanted))
        if isinstance(error, StoreFailed):
            return error
        self._saved = wanted
        return None
