import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.ports import ReadAvailableMemory
from orbit.agent.domain.memory import (
    MEMORY_RECHECK,
    Memory,
    MemoryWait,
    convert_to_shown_memory,
    is_short_of_memory,
)
from orbit.execution import ignore_change
from orbit.execution.cancelling import stop
from orbit.execution.racing import run_unless
from orbit.execution.sleeping import Sleep, sleep_for


def _unread() -> Memory | None:
    return None


async def _await_end(polling: asyncio.Task[None]) -> None:
    await asyncio.shield(polling)


@dataclass(frozen=True, eq=False)
class _Waiter:
    group: str
    member: str
    asker: str | None
    dropped: asyncio.Event
    passed: asyncio.Event

    def at(self, group: str, member: str | None, asker: str | None = None) -> bool:
        return self.group == group and member in (None, self.member) and asker in (None, self.asker)


class MemoryGate:
    """A gate that lets every run pass where the free memory can't be read. ``changed`` is called
    whenever a run starts or stops waiting, or the free memory shown to the runs waiting changes:
    at most once per reading."""

    def __init__(
        self,
        read: ReadAvailableMemory = _unread,
        sleep: Sleep = sleep_for,
        changed: Callable[[], None] = ignore_change,
    ) -> None:
        self._read = read
        self._sleep = sleep
        self.changed = changed
        self._needed: Memory | None = None
        self._free: dict[_Waiter, Memory] = {}
        self._polling: asyncio.Task[None] | None = None

    def set_needed(self, needed: Memory | None) -> None:
        self._needed = needed

    def find_waits(self, group: str, member: str) -> tuple[MemoryWait, ...]:
        """The waits of the runs of the ``group``'s ``member``, in the order they began."""
        needed = self._needed
        if needed is None:
            return ()
        return tuple(
            MemoryWait(waiter.asker, free, needed)
            for waiter, free in self._free.items()
            if waiter.at(group, member)
        )

    async def wait(self, group: str, member: str, asker: str | None = None) -> bool:
        """Wait, with no timeout, until enough memory is free; returns whether the run may start,
        false if its wait was dropped. Cancelled, it stops waiting."""
        free = self._read()
        if not is_short_of_memory(free, self._needed):
            return True
        assert free is not None
        waiter = _Waiter(group, member, asker, asyncio.Event(), asyncio.Event())
        self._free[waiter] = convert_to_shown_memory(free)
        self.changed()
        try:
            await run_unless(waiter.passed.wait(), self._end_early(waiter, self._poll()))
            return waiter.passed.is_set()
        finally:
            await self._leave(waiter)

    def drop(self, group: str, member: str | None = None, asker: str | None = None) -> None:
        for waiter in self._free:
            if waiter.at(group, member, asker):
                waiter.dropped.set()

    async def _end_early(self, waiter: _Waiter, polling: asyncio.Task[None]) -> None:
        await run_unless(waiter.dropped.wait(), _await_end(polling))

    def _poll(self) -> asyncio.Task[None]:
        if self._polling is None or self._polling.done():
            self._polling = asyncio.create_task(self._poll_while_waited())
        return self._polling

    async def _leave(self, waiter: _Waiter) -> None:
        if waiter not in self._free:
            return
        del self._free[waiter]
        self.changed()
        polling = self._polling
        if self._free or polling is None or polling.done():
            return
        self._polling = None
        await stop(polling)

    async def _poll_while_waited(self) -> None:
        while self._free:
            await self._sleep(MEMORY_RECHECK)
            self._recheck(self._read())

    def _recheck(self, free: Memory | None) -> None:
        if is_short_of_memory(free, self._needed):
            assert free is not None
            self._show(convert_to_shown_memory(free))
            return
        passing = [waiter for waiter in self._free if not waiter.dropped.is_set()]
        for waiter in passing:
            del self._free[waiter]
            waiter.passed.set()
        if passing:
            self.changed()

    def _show(self, shown: Memory) -> None:
        if all(free == shown for free in self._free.values()):
            return
        self._free = dict.fromkeys(self._free, shown)
        self.changed()


@dataclass(frozen=True)
class MemorySeat:
    gate: Callable[[], MemoryGate]
    group: str
    member: Callable[[], str]
    containers: Callable[[], ContainerMemory]

    async def wait(self, asker: str | None = None) -> bool:
        return await self.gate().wait(self.group, self.member(), asker)

    def drop(self, asker: str | None = None) -> None:
        self.gate().drop(self.group, self.member(), asker)

    @property
    def waits(self) -> tuple[MemoryWait, ...]:
        """The runs' waits for free memory, in the order they began, then the containers'
        waits, in theirs."""
        member = self.member()
        gated = self.gate().find_waits(self.group, member)
        return (*gated, *self.containers().find_waits(self.group, member))


UNGATED = MemoryGate()
