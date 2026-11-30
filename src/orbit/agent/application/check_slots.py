"""How many check runs go at once across the workspaces a control plane serves: a task's
verification, an agent's ``run_check``, a startup check or a named set's run each takes a slot for
its whole run, setup included, and gives it back however it ends, and while every slot is taken
it waits in line, behind those that asked before it, as coders do for theirs."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.coder_slots import CoderSlots
from orbit.agent.domain.activity import CheckPlace

BACKGROUND = ""
"""The session of the check runs no session owns, the startup check and the sets' runs, so
switching sessions leaves their places in line, and a session's wait doesn't count them."""


class CheckSlots(CoderSlots):
    """``limit`` slots for check runs, or as many as asked for if it's 0, taken first come,
    first served, as :class:`CoderSlots` takes coders'. ``changed`` is called whenever the line
    changes, so positions in it may have."""


@dataclass(frozen=True)
class CheckSeat:
    """A workspace's seat at the check slots ``slots`` gives, for the workspace ``workspace``'s
    session ``session`` says, the open one or :data:`BACKGROUND`."""

    slots: Callable[[], CheckSlots]
    workspace: str
    session: Callable[[], str]

    async def acquire(self, asker: str | None = None) -> bool:
        """Take a slot for the task ``asker``, if a task asks, as :meth:`CheckSlots.acquire`
        does."""
        return await self.slots().acquire(self.workspace, self.session(), asker)

    def release(self) -> None:
        """Give back a slot taken."""
        self.slots().release()

    @asynccontextmanager
    async def hold(self, asker: str | None = None) -> AsyncIterator[None]:
        """Hold a slot for the block, for the task ``asker``, if a task asks, waiting in line
        for one first, and give it back however the block ends. A place dropped from the line
        ends the wait cancelled, running nothing, as a run whose wait for a coder was dropped
        ends."""
        if not await self.acquire(asker):
            raise asyncio.CancelledError
        try:
            yield
        finally:
            self.release()

    def drop(self) -> None:
        """Drop the session's place in line, if it waits in it."""
        self.slots().drop(self.workspace, self.session())

    @property
    def busy(self) -> int:
        """How many check runs' slots are taken."""
        return self.slots().taken

    @property
    def position(self) -> int | None:
        """Where the session waits in line, 1 next; none if it doesn't."""
        return self.slots().position(self.workspace, self.session())

    @property
    def places(self) -> tuple[CheckPlace, ...]:
        """The session's places in line, each with the task that waits in it, in line's
        order."""
        askers = self.slots().find_askers(self.workspace, self.session())
        return tuple(CheckPlace(asker, position) for position, asker in askers)


_UNCAPPED_SLOTS = CheckSlots()


UNCAPPED = CheckSeat(lambda: _UNCAPPED_SLOTS, BACKGROUND, lambda: BACKGROUND)
"""A seat at slots without a cap, so its runs never wait: where checks run outside a control
plane."""
