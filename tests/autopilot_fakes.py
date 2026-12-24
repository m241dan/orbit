from collections.abc import Awaitable, Callable

from orbit.agent.application.autopilot import AutopilotParts, HandleCommand, WorkLaneState
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.usage_limits import Outages
from orbit.protocol import Event, UsageChanged


def carry_on_nowhere(note: str) -> None: ...


def drop_no_carry_ons() -> bool:
    return False


def carry_on_none() -> bool:
    return False


def await_no_reply() -> bool:
    return False


def post_nowhere(event: Event) -> None: ...


def fetch_no_usage() -> UsageChanged | None:
    return None


async def save_nothing() -> None: ...
def check_nothing() -> None: ...


def autopilot_parts(
    board: TaskBoard,
    handle: HandleCommand,
    lane: WorkLaneState,
    post: Callable[[Event], Awaitable[None]],
) -> AutopilotParts:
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
        awaiting_reply=await_no_reply,
        pause=LimitPause(),
        usage=fetch_no_usage,
        outages=Outages(),
        announce=post_nowhere,
        save=save_nothing,
    )
