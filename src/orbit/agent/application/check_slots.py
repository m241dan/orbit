import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory
from orbit.agent.application.memory_gate import UNGATED, MemoryGate
from orbit.agent.domain.activity import CheckPlace
from orbit.agent.domain.memory import Memory
from orbit.execution.slots import Seat, Slots

BACKGROUND = ""


CheckSlots = Slots


def _find_ungated() -> MemoryGate:
    return UNGATED


def _find_unlimited() -> ContainerMemory:
    return UNLIMITED


@dataclass(frozen=True)
class CheckSeat(Seat):
    """A workspace's seat at the check slots. A place dropped from the line, or a wait for memory
    dropped, ends :meth:`hold`'s wait cancelled, running nothing."""

    memory: Callable[[], MemoryGate] = _find_ungated
    containers: Callable[[], ContainerMemory] = _find_unlimited
    limit: Memory | None = None

    @asynccontextmanager
    async def hold(self, asker: str | None = None) -> AsyncIterator[None]:
        async with super().hold(asker):
            if not await self.memory().wait(self.group, self.member(), asker):
                raise asyncio.CancelledError
            async with self.containers().hold(self.group, self.member(), asker, self.limit):
                yield

    def drop(self) -> None:
        super().drop()
        self.memory().drop(self.group, self.member())

    @property
    def places(self) -> tuple[CheckPlace, ...]:
        askers = self.slots().find_askers(self.group, self.member())
        return tuple(CheckPlace(asker, position) for position, asker in askers)


_UNCAPPED_SLOTS = Slots()


UNCAPPED = CheckSeat(lambda: _UNCAPPED_SLOTS, BACKGROUND, lambda: BACKGROUND)
