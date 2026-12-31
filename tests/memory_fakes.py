import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_SIZES
from orbit.agent.domain.memory import Memory, MemoryGate, MemoryHolding, MemoryRank, MemoryWait

TODAYS_GATE = MemoryGate("as_today", DEFAULT_MEMORY_SIZES, None)

POD_ROOM_GATE = MemoryGate("pod_room", DEFAULT_MEMORY_SIZES, None)


def as_pod(rank: MemoryRank) -> MemoryHolding:
    return MemoryHolding(rank, "pod", "lends")


def as_turn(rank: MemoryRank) -> MemoryHolding:
    return MemoryHolding(rank, "agent", "lends")


def wait_in_bytes(task_id: str | None, free: int, needed: int) -> MemoryWait:
    return MemoryWait(task_id, Memory(bytes=free), Memory(bytes=needed))


class RankedMemory(ContainerMemory):
    """Containers' memory, unlimited, noting in :attr:`holds` each hold's group, member, limit and
    the rank it waits at, and in :attr:`holdings` each hold's whole holding."""

    def __init__(self) -> None:
        super().__init__(TODAYS_GATE)
        self.holds: list[tuple[str, str, Memory | None, MemoryRank]] = []
        self.holdings: list[MemoryHolding] = []

    @property
    def ranks(self) -> list[MemoryRank]:
        return [rank for _, _, _, rank in self.holds]

    @asynccontextmanager
    async def hold(
        self,
        group: str,
        member: str,
        asker: str | None,
        limit: Memory | None,
        holding: MemoryHolding,
    ) -> AsyncIterator[None]:
        self.holds.append((group, member, limit, holding.rank))
        self.holdings.append(holding)
        async with super().hold(group, member, asker, limit, holding):
            yield


class GatedMemory(ContainerMemory):
    """Containers' memory, held only once :attr:`opened` is set, with :attr:`waiting` holds in
    line for it and :attr:`holding` holding it."""

    def __init__(self) -> None:
        super().__init__(TODAYS_GATE)
        self.opened = asyncio.Event()
        self.waiting = 0
        self.holding = 0

    @asynccontextmanager
    async def hold(
        self,
        group: str,
        member: str,
        asker: str | None,
        limit: Memory | None,
        holding: MemoryHolding,
    ) -> AsyncIterator[None]:
        self.waiting += 1
        try:
            await self.opened.wait()
        finally:
            self.waiting -= 1
        self.holding += 1
        try:
            yield
        finally:
            self.holding -= 1
