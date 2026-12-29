import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace

from orbit.agent.application.ports import FindCapacity, RuntimeFailed
from orbit.agent.domain.memory import (
    NO_MEMORY,
    Memory,
    MemoryNeed,
    MemoryRank,
    MemoryWait,
    count_borrowed,
    find_passing,
    is_passing_at_once,
)
from orbit.execution import ignore_change
from orbit.tracing import AttributeKey, SpanEventName, current_span

HoldMemory = Callable[[Memory | None], AbstractAsyncContextManager[None]]


@dataclass(frozen=True, eq=False)
class _Waiter:
    group: str
    member: str
    asker: str | None
    limit: Memory
    rank: MemoryRank
    passed: asyncio.Future[bool]

    @property
    def need(self) -> MemoryNeed:
        return MemoryNeed(self.limit, self.rank)

    def is_at(self, group: str, member: str | None) -> bool:
        return self.group == group and member in (None, self.member)


class ContainerMemory:
    """A gate that lets a container start while the runner's capacity, less the limits held,
    covers its limit, or at once when its asker holds memory, holding the others in line: those
    ranked ahead first-come, first-served, those ranked behind in turn only while none ahead
    waits, and those ranked last only while none ahead or behind waits; without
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
        self._held: dict[tuple[str, str], Memory] = {}

    def find_waits(self, group: str, member: str) -> tuple[MemoryWait, ...]:
        free = max((self._capacity or NO_MEMORY) - self._reserved, NO_MEMORY)
        return tuple(
            MemoryWait(waiter.asker, free, waiter.limit)
            for waiter in self._line
            if (waiter.group, waiter.member) == (group, member)
        )

    @asynccontextmanager
    async def hold(
        self, group: str, member: str, asker: str | None, limit: Memory | None, rank: MemoryRank
    ) -> AsyncIterator[None]:
        """Hold ``limit`` for a container of the ``group``'s ``member`` for the block, waiting in
        line at ``rank`` first, and give it back however the block ends, borrowing what
        ``asker``'s other containers hold. Cancelled while waiting, it leaves the line holding
        nothing; a wait dropped by :meth:`drop` ends cancelled the same way."""
        capacity = None if limit is None else await self._read_capacity()
        if limit is None or capacity is None:
            yield
            return
        async with self._hold_borrowing(
            _Waiter(group, member, asker, limit, rank, asyncio.get_running_loop().create_future()),
            capacity,
        ):
            yield

    @asynccontextmanager
    async def _hold_borrowing(self, waiter: _Waiter, capacity: Memory) -> AsyncIterator[None]:
        key = None if waiter.asker is None else (waiter.group, waiter.asker)
        lent = NO_MEMORY if key is None else self._lent.get(key, NO_MEMORY)
        held = NO_MEMORY if key is None else self._held.get(key, NO_MEMORY)
        borrowed = count_borrowed(waiter.limit, lent)
        rest = waiter.limit - borrowed
        _add_to(self._lent, key, -borrowed)
        try:
            await self._take(replace(waiter, limit=rest), capacity, waiter.limit, held)
            _add_to(self._lent, key, rest)
            _add_to(self._held, key, rest)
            try:
                yield
            finally:
                _add_to(self._held, key, -rest)
                _add_to(self._lent, key, -rest)
                self._give_back(rest)
        finally:
            _add_to(self._lent, key, borrowed)

    async def _read_capacity(self) -> Memory | None:
        async with self._finding:
            if self._capacity is None and self._find_capacity is not None:
                self._capacity = await _find(self._find_capacity)
            return self._capacity

    async def _take(self, waiter: _Waiter, capacity: Memory, limit: Memory, held: Memory) -> None:
        needs = [each.need for each in self._line]
        need = MemoryNeed(limit, waiter.rank)
        if is_passing_at_once(capacity, self._reserved, needs, need, held):
            self._reserved += waiter.limit
            return
        self._line.append(waiter)
        self.changed()
        try:
            admitted = await asyncio.shield(waiter.passed)
        except asyncio.CancelledError:
            self._leave(waiter)
            raise
        if not admitted:
            raise asyncio.CancelledError

    def drop(self, group: str, member: str | None = None) -> None:
        """End the waits in line of the ``group``'s ``member``, or of its every one if none is
        given, cancelled, holding nothing."""
        dropped = [waiter for waiter in self._line if waiter.is_at(group, member)]
        if not dropped:
            return
        for waiter in dropped:
            self._line.remove(waiter)
            waiter.passed.set_result(False)
        self._admit()
        self.changed()

    def _leave(self, waiter: _Waiter) -> None:
        if waiter in self._line:
            self._line.remove(waiter)
            self._admit()
            self.changed()
        elif waiter.passed.result():
            self._give_back(waiter.limit)

    def _give_back(self, limit: Memory) -> None:
        self._reserved -= limit
        if self._line:
            self._admit()
            self.changed()

    def _admit(self) -> None:
        needs = [waiter.need for waiter in self._line]
        at = find_passing(self._capacity or NO_MEMORY, self._reserved, needs)
        passing = [self._line[each] for each in at]
        for waiter in passing:
            self._reserved += waiter.limit
            waiter.passed.set_result(True)
            self._line.remove(waiter)


def _add_to(
    table: dict[tuple[str, str], Memory], key: tuple[str, str] | None, memory: Memory
) -> None:
    if key is None:
        return
    total = table.get(key, NO_MEMORY) + memory
    if total != NO_MEMORY:
        table[key] = total
    else:
        table.pop(key, None)


async def _find(find_capacity: FindCapacity) -> Memory | None:
    try:
        return await find_capacity()
    except RuntimeFailed as error:
        current_span().event(
            SpanEventName.HABITAT_CAPACITY_UNREAD, {AttributeKey.ERROR_MESSAGE: str(error)}
        )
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
