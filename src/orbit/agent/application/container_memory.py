import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace

from orbit.agent.application.ports import FindCapacity, RuntimeFailed
from orbit.agent.domain.memory import (
    NO_MEMORY,
    Memory,
    MemoryWait,
    count_borrowed,
    count_passing,
    is_passing_at_once,
)
from orbit.execution import ignore_change
from orbit.tracing import SpanEventName, current_span

HoldMemory = Callable[[Memory | None], AbstractAsyncContextManager[None]]


@dataclass(frozen=True, eq=False)
class _Waiter:
    group: str
    member: str
    asker: str | None
    limit: Memory
    passed: asyncio.Event


class ContainerMemory:
    """A gate that lets a container start while the runner's capacity, less the limits held,
    covers its limit, holding the others in one first-come, first-served line; without
    ``find_capacity`` every container passes. ``changed`` is called whenever a container starts
    or stops waiting, or the memory the waiting are shown free changes."""

    def __init__(
        self, find_capacity: FindCapacity | None = None, changed: Callable[[], None] = ignore_change
    ) -> None:
        self._find_capacity = find_capacity
        self.changed = changed
        self._capacity: Memory | None = None
        self._finding = asyncio.Lock()
        self._reserved = NO_MEMORY
        self._line: list[_Waiter] = []
        self._lent: dict[tuple[str, str], Memory] = {}

    def find_waits(self, group: str, member: str) -> tuple[MemoryWait, ...]:
        free = max((self._capacity or NO_MEMORY) - self._reserved, NO_MEMORY)
        return tuple(
            MemoryWait(waiter.asker, free, waiter.limit)
            for waiter in self._line
            if (waiter.group, waiter.member) == (group, member)
        )

    @asynccontextmanager
    async def hold(
        self, group: str, member: str, asker: str | None, limit: Memory | None
    ) -> AsyncIterator[None]:
        """Hold ``limit`` for a container of the ``group``'s ``member`` for the block, waiting in
        line first, and give it back however the block ends, borrowing what ``asker``'s other
        containers hold. Cancelled while waiting, it leaves the line holding nothing."""
        capacity = None if limit is None else await self._read_capacity()
        if limit is None or capacity is None:
            yield
            return
        async with self._hold_borrowing(
            _Waiter(group, member, asker, limit, asyncio.Event()), capacity
        ):
            yield

    @asynccontextmanager
    async def _hold_borrowing(self, waiter: _Waiter, capacity: Memory) -> AsyncIterator[None]:
        key = None if waiter.asker is None else (waiter.group, waiter.asker)
        lent = NO_MEMORY if key is None else self._lent.get(key, NO_MEMORY)
        borrowed = count_borrowed(waiter.limit, lent)
        rest = waiter.limit - borrowed
        self._add_lent(key, -borrowed)
        try:
            await self._take(replace(waiter, limit=rest), capacity, waiter.limit, lent)
            self._add_lent(key, rest)
            try:
                yield
            finally:
                self._add_lent(key, -rest)
                self._give_back(rest)
        finally:
            self._add_lent(key, borrowed)

    def _add_lent(self, key: tuple[str, str] | None, memory: Memory) -> None:
        if key is None:
            return
        lent = self._lent.get(key, NO_MEMORY) + memory
        if lent != NO_MEMORY:
            self._lent[key] = lent
        else:
            self._lent.pop(key, None)

    async def _read_capacity(self) -> Memory | None:
        async with self._finding:
            if self._capacity is None and self._find_capacity is not None:
                self._capacity = await _find(self._find_capacity)
            return self._capacity

    async def _take(self, waiter: _Waiter, capacity: Memory, limit: Memory, lent: Memory) -> None:
        needs = [each.limit for each in self._line]
        if is_passing_at_once(capacity, self._reserved, needs, limit, lent):
            self._reserved += waiter.limit
            return
        self._line.append(waiter)
        self.changed()
        try:
            await waiter.passed.wait()
        except asyncio.CancelledError:
            self._leave(waiter)
            raise

    def _leave(self, waiter: _Waiter) -> None:
        if waiter.passed.is_set():
            self._give_back(waiter.limit)
            return
        self._line.remove(waiter)
        self._admit()
        self.changed()

    def _give_back(self, limit: Memory) -> None:
        self._reserved -= limit
        if self._line:
            self._admit()
            self.changed()

    def _admit(self) -> None:
        needs = [waiter.limit for waiter in self._line]
        passing = self._line[: count_passing(self._capacity or NO_MEMORY, self._reserved, needs)]
        for waiter in passing:
            self._reserved += waiter.limit
            waiter.passed.set()
        del self._line[: len(passing)]


async def _find(find_capacity: FindCapacity) -> Memory | None:
    try:
        return await find_capacity()
    except RuntimeFailed as error:
        current_span().event(SpanEventName.HABITAT_CAPACITY_UNREAD, {"error": str(error)})
        return None


UNLIMITED = ContainerMemory()


@dataclass(frozen=True)
class ContainerWaits:
    containers: Callable[[], ContainerMemory]
    group: str
    member: Callable[[], str]

    @property
    def waits(self) -> tuple[MemoryWait, ...]:
        return self.containers().find_waits(self.group, self.member())
