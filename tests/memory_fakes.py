from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.memory import Memory, MemoryRank, MemoryWait


def wait_in_bytes(task_id: str | None, free: int, needed: int) -> MemoryWait:
    return MemoryWait(task_id, Memory(bytes=free), Memory(bytes=needed))


class RankedMemory(ContainerMemory):
    """Containers' memory, unlimited, noting in :attr:`holds` each hold's group, member, limit and
    the rank it waits at."""

    def __init__(self) -> None:
        super().__init__()
        self.holds: list[tuple[str, str, Memory | None, MemoryRank]] = []

    @property
    def ranks(self) -> list[MemoryRank]:
        return [rank for _, _, _, rank in self.holds]

    @asynccontextmanager
    async def hold(
        self, group: str, member: str, asker: str | None, limit: Memory | None, rank: MemoryRank
    ) -> AsyncIterator[None]:
        self.holds.append((group, member, limit, rank))
        async with super().hold(group, member, asker, limit, rank):
            yield
