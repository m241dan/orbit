import asyncio
from contextlib import suppress

from orbit.agent.application.failures import outcome
from orbit.agent.application.ports import SeqMark, StoreFailed


class MarkReservations:
    """A reservation that fails is tried again with the next asked for, or as this closes."""

    def __init__(self, mark: SeqMark) -> None:
        self._mark = mark
        self._asked = 0
        self._reserved = 0
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self._failure: BaseException | None = None

    def reserve(self, seq: int) -> None:
        if self._closed:
            return
        self._asked = max(self._asked, seq)
        if self._task is None or self._task.done():
            self._collect()
            self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while self._asked > self._reserved:
            seq = self._asked
            if isinstance(await outcome(self._mark.reserve(seq)), StoreFailed):
                return
            self._reserved = seq

    def _collect(self) -> None:
        if self._task is not None:
            failure = self._task.exception()
            self._failure = self._failure or failure

    async def close(self) -> None:
        """Reserve those still to be, trying again any that failed, and stop reserving; raises the
        first unexpected error reserving, if there was one."""
        self._closed = True
        if self._task is not None:
            with suppress(Exception):
                await self._task
            self._collect()
        await self._run()
        if self._failure is not None:
            raise self._failure
