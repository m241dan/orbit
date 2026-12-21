"""How many check runs go at once across the workspaces a control plane serves: a task's
verification, an agent's ``run_check``, a habitat's proof or a named set's run each takes a slot for
its whole run, setup included, and gives it back however it ends, and while every slot is taken
it waits in line, behind those that asked before it, as coders do for theirs. Holding its slot,
it passes the memory gate before it runs, then, while habitats are enabled, holds its container's
memory limit at the gate on containers' limits for the rest of its run."""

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
"""The session of the check runs no session owns, the habitat's proof and the sets' runs, so
switching sessions leaves their places in line, and a session's wait doesn't count them."""


CheckSlots = Slots
"""The check runs' slots, :class:`Slots` keyed by workspace and session, taken as coders'
are."""


def _find_ungated() -> MemoryGate:
    """The gate no run waits at."""
    return UNGATED


def _find_unlimited() -> ContainerMemory:
    """The gate on containers' limits no container waits at."""
    return UNLIMITED


@dataclass(frozen=True)
class CheckSeat(Seat):
    """A workspace's seat at the check slots ``slots`` gives, for the workspace ``group``'s
    session ``member`` says, the open one or :data:`BACKGROUND`, at the ``memory`` gate, none
    by default, and at the gate on ``containers``' limits, none by default, where each run holds
    a container's ``limit``, if any. A place dropped from the line, or a wait
    for memory dropped, ends :meth:`hold`'s wait cancelled, running nothing, as a run whose wait
    for a coder was dropped ends."""

    memory: Callable[[], MemoryGate] = _find_ungated
    containers: Callable[[], ContainerMemory] = _find_unlimited
    limit: Memory | None = None

    @asynccontextmanager
    async def hold(self, asker: str | None = None) -> AsyncIterator[None]:
        """Hold a slot for the block, as :meth:`Seat.hold` does, then wait at the memory gate
        for enough free memory, then hold a container's limit at the gate on containers'
        limits, as :meth:`ContainerMemory.hold` does, before it runs, keeping the slot
        meanwhile."""
        async with super().hold(asker):
            if not await self.memory().wait(self.group, self.member(), asker):
                raise asyncio.CancelledError
            async with self.containers().hold(self.group, self.member(), asker, self.limit):
                yield

    def drop(self) -> None:
        """Drop the member's places in line and its waits for memory."""
        super().drop()
        self.memory().drop(self.group, self.member())

    @property
    def places(self) -> tuple[CheckPlace, ...]:
        """The session's places in line, each with the task that waits in it, in line's
        order."""
        askers = self.slots().find_askers(self.group, self.member())
        return tuple(CheckPlace(asker, position) for position, asker in askers)


_UNCAPPED_SLOTS = Slots()


UNCAPPED = CheckSeat(lambda: _UNCAPPED_SLOTS, BACKGROUND, lambda: BACKGROUND)
"""A seat at slots without a cap, so its runs never wait: where checks run outside a control
plane."""
