from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory
from orbit.agent.domain.activity import CheckPlace
from orbit.agent.domain.memory import Memory, MemoryHolding, MemoryRank
from orbit.execution.slots import Seat, Slots

BACKGROUND = ""


CheckSlots = Slots


def _find_unlimited() -> ContainerMemory:
    return UNLIMITED


@dataclass(frozen=True)
class CheckSeat(Seat):
    """A workspace's seat at the check slots, holding its containers' memory as a Forge pod's
    before it takes a slot, so no slot is held while memory is waited for."""

    containers: Callable[[], ContainerMemory] = _find_unlimited
    limit: Memory | None = None

    @asynccontextmanager
    async def hold(  # type: ignore[override]
        self, rank: MemoryRank, asker: str | None = None
    ) -> AsyncIterator[None]:
        async with (
            self.containers().hold(
                self.group, self.member(), asker, self.limit, MemoryHolding(rank, "pod", "lends")
            ),
            super().hold(asker),
        ):
            yield

    def drop(self) -> None:
        """Drop the member's places in the slots' line and its waits for memory."""
        super().drop()
        self.containers().drop(self.group, self.member())

    @property
    def places(self) -> tuple[CheckPlace, ...]:
        askers = self.slots().find_askers(self.group, self.member())
        return tuple(CheckPlace(asker, position) for position, asker in askers)


_UNCAPPED_SLOTS = Slots()


UNCAPPED = CheckSeat(lambda: _UNCAPPED_SLOTS, BACKGROUND, lambda: BACKGROUND)
