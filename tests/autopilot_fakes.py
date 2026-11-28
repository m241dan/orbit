"""Parts for an autopilot under test, whose planner seat, usage, announcing and saving do
nothing until a test replaces them with fakes of its own."""

from collections.abc import Awaitable, Callable

from orbit.agent.application.autopilot import AutopilotParts, HandleCommand, WorkLaneState
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.usage_limits import Outages
from orbit.protocol import Event, UsageChanged


def carry_on_nowhere(note: str) -> None:
    """Carry on no turn."""


def drop_no_carry_ons() -> bool:
    """Drop no turn carrying on; there was none."""
    return False


def carry_on_none() -> bool:
    """No turn carrying on waits or runs."""
    return False


def post_nowhere(event: Event) -> None:
    """Publish nothing."""


def fetch_no_usage() -> UsageChanged | None:
    """No usage fetched."""
    return None


async def save_nothing() -> None:
    """Save nothing."""


def check_nothing() -> None:
    """Refuse nothing; the session is never halted."""


def autopilot_parts(
    board: TaskBoard,
    handle: HandleCommand,
    lane: WorkLaneState,
    post: Callable[[Event], Awaitable[None]],
) -> AutopilotParts:
    """The parts of an autopilot on ``board``, handling the work commands with ``handle``, with
    the work lane's state in ``lane`` and publishing with ``post``, at the ``auto`` depth and
    never halted, with no planner seat, no usage fetched and no outages, announcing and saving
    nothing; a test swaps in its own fakes with :func:`dataclasses.replace`."""
    return AutopilotParts(
        board=board,
        handle=handle,
        lane=lane,
        depth=lambda: "auto",
        check=check_nothing,
        post=post,
        carry_on=carry_on_nowhere,
        drop_carry_ons=drop_no_carry_ons,
        carrying_on=carry_on_none,
        pause=LimitPause(),
        usage=fetch_no_usage,
        outages=Outages(),
        announce=post_nowhere,
        save=save_nothing,
    )
