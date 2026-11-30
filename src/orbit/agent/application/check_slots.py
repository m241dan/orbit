"""How many check runs go at once across the workspaces a control plane serves: a task's
verification, an agent's ``run_check``, a startup check or a named set's run each takes a slot for
its whole run, setup included, and gives it back however it ends, and while every slot is taken
it waits in line, behind those that asked before it, as coders do for theirs."""

from dataclasses import dataclass

from orbit.agent.domain.activity import CheckPlace
from orbit.execution.slots import Seat, Slots

BACKGROUND = ""
"""The session of the check runs no session owns, the startup check and the sets' runs, so
switching sessions leaves their places in line, and a session's wait doesn't count them."""


CheckSlots = Slots
"""The check runs' slots, :class:`Slots` keyed by workspace and session, taken as coders'
are."""


@dataclass(frozen=True)
class CheckSeat(Seat):
    """A workspace's seat at the check slots ``slots`` gives, for the workspace ``group``'s
    session ``member`` says, the open one or :data:`BACKGROUND`. A place dropped from the line
    ends :meth:`hold`'s wait cancelled, running nothing, as a run whose wait for a coder was
    dropped ends."""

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
