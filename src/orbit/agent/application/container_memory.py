import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace

from orbit.agent.application.ports import FindCapacity, RuntimeFailed
from orbit.agent.domain.memory import (
    NO_MEMORY,
    GateRules,
    HeldMemory,
    HolderKind,
    Memory,
    MemoryGate,
    MemoryHolding,
    MemoryNeed,
    MemoryRank,
    MemorySizes,
    MemoryWait,
    WaitingNeed,
    choose_borrowing,
    choose_gate_rules,
    choose_lending,
    count_borrowed,
    find_gate_passing,
    find_places_waited_for,
    is_gate_passing_at_once,
    is_pod_counted,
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
    held: Memory
    holding: MemoryHolding
    passed: asyncio.Future[bool]

    @property
    def rank(self) -> MemoryRank:
        return self.holding.rank

    @property
    def kind(self) -> HolderKind:
        return self.holding.kind

    @property
    def need(self) -> MemoryNeed:
        return MemoryNeed(self.limit, self.rank, self.kind)

    @property
    def waiting(self) -> WaitingNeed:
        borrowing = choose_borrowing(self.limit, self.held)
        return WaitingNeed(self.need, borrowing, self.holding.start)

    def is_at(self, group: str, member: str | None) -> bool:
        return self.group == group and member in (None, self.member)


class ContainerMemory:
    """A gate that lets a container start while the runner's capacity, less the limits held,
    covers its limit, or at once when its asker holds memory, holding the others in line: those
    ranked ahead first-come, first-served, those ranked behind in turn only while none ahead
    waits, and those ranked last only while none ahead or behind waits; ``gate``'s line also
    keeps room for a Forge pod between agents, pods and rounds, and lets no more than its
    ``local_pods`` pods run at once, whatever their memory. Without ``find_capacity`` every
    container passes but for that count. ``changed`` is called whenever a container starts or
    stops waiting, or the memory the waiting are shown free changes."""

    def __init__(
        self,
        gate: MemoryGate,
        find_capacity: FindCapacity | None = None,
        changed: Callable[[], None] = ignore_change,
    ) -> None:
        self._gate = gate
        self._find_capacity = find_capacity
        self.changed = changed
        self._capacity: Memory | None = None
        self._finding = asyncio.Lock()
        self._reserved = HeldMemory()
        self._line: list[_Waiter] = []
        self._lent: dict[tuple[str, str], Memory] = {}
        self._held: dict[tuple[str, str], Memory] = {}

    def find_waits(self, group: str, member: str) -> tuple[MemoryWait, ...]:
        free = max((self._capacity or NO_MEMORY) - self._reserved.total, NO_MEMORY)
        needs = [waiter.need for waiter in self._line]
        places = find_places_waited_for(self._gate.local_pods, self._reserved.pod_count, needs)
        return tuple(
            MemoryWait(waiter.asker, free, waiter.limit, waiter.holding.work, pod_places)
            for waiter, pod_places in zip(self._line, places, strict=True)
            if (waiter.group, waiter.member) == (group, member)
        )

    @asynccontextmanager
    async def hold(
        self,
        group: str,
        member: str,
        asker: str | None,
        limit: Memory | None,
        holding: MemoryHolding,
    ) -> AsyncIterator[None]:
        """Hold ``limit`` for a container of the ``group``'s ``member`` for the block, waiting in
        line at ``holding``'s rank as its kind first, and give it back however the block ends,
        borrowing what ``asker``'s other containers lend, and lending its own as ``holding``
        says. Cancelled while waiting, it leaves the line holding nothing; a wait dropped by
        :meth:`drop` ends cancelled the same way."""
        capacity = None if limit is None else await self._read_capacity()
        gated = None if capacity is None else limit
        if gated is None and not is_pod_counted(self._gate, holding.kind):
            yield
            return
        future = asyncio.get_running_loop().create_future()
        waiter = _Waiter(
            group, member, asker, NO_MEMORY if gated is None else gated, NO_MEMORY, holding, future
        )
        async with self._hold_borrowing(waiter):
            yield

    @asynccontextmanager
    async def _hold_borrowing(self, waiter: _Waiter) -> AsyncIterator[None]:
        key = None if waiter.asker is None else (waiter.group, waiter.asker)
        lending = choose_lending(self._gate.line, waiter.holding.lending)
        lender = key if lending == "lends" else None
        lent, held = _find_in(self._lent, key), _find_in(self._held, key)
        borrowed = count_borrowed(waiter.limit, lent)
        rest = waiter.limit - borrowed
        _add_to(self._lent, key, -borrowed)
        try:
            await self._take(replace(waiter, limit=rest, held=held))
            _add_to(self._lent, lender, rest)
            _add_to(self._held, lender, rest)
            try:
                yield
            finally:
                _add_to(self._held, lender, -rest)
                _add_to(self._lent, lender, -rest)
                self._give_back(waiter.kind, rest)
        finally:
            _add_to(self._lent, key, borrowed)

    async def _read_capacity(self) -> Memory | None:
        async with self._finding:
            if self._capacity is None and self._find_capacity is not None:
                self._capacity = await _find(self._find_capacity)
            return self._capacity

    async def _take(self, waiter: _Waiter) -> None:
        line = [each.waiting for each in self._line]
        if is_gate_passing_at_once(self._rules, self._reserved, line, waiter.waiting):
            self._reserved = self._reserved.take(waiter.kind, waiter.limit)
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

    @property
    def _rules(self) -> GateRules:
        return choose_gate_rules(self._gate, self._capacity or NO_MEMORY)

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
            self._give_back(waiter.kind, waiter.limit)

    def _give_back(self, kind: HolderKind, limit: Memory) -> None:
        self._reserved = self._reserved.give_back(kind, limit)
        if self._line:
            self._admit()
            self.changed()

    def _admit(self) -> None:
        line = [waiter.waiting for waiter in self._line]
        at = find_gate_passing(self._rules, self._reserved, line)
        passing = [self._line[each] for each in at]
        for waiter in passing:
            self._reserved = self._reserved.take(waiter.kind, waiter.limit)
            waiter.passed.set_result(True)
            self._line.remove(waiter)


def _find_in(table: dict[tuple[str, str], Memory], key: tuple[str, str] | None) -> Memory:
    return NO_MEMORY if key is None else table.get(key, NO_MEMORY)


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


UNLIMITED = ContainerMemory(MemoryGate("as_today", MemorySizes(None, None, None), None))


@dataclass(frozen=True)
class ContainerWaits:
    containers: Callable[[], ContainerMemory]
    group: str
    member: Callable[[], str]

    @property
    def waits(self) -> tuple[MemoryWait, ...]:
        return self.containers().find_waits(self.group, self.member())
