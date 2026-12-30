from collections.abc import Awaitable, Callable, Mapping

from orbit.agent.application.autopilot import AutopilotParts, HandleCommand, WorkLaneState
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenario_runs import UnfinishedVerdict
from orbit.agent.domain.scenarios import StoredScenario
from orbit.agent.domain.usage_limits import Outages
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import Event
from tests.agent_fakes import find_no_usage


def drop_no_carry_ons() -> bool:
    return False


def carry_on_none() -> bool:
    return False


def await_no_reply() -> bool:
    return False


def hold_no_scenarios() -> tuple[StoredScenario, ...]:
    return ()


def run_no_scenarios() -> frozenset[int]:
    return frozenset()


def find_no_unfinished_runs() -> Mapping[int, UnfinishedVerdict]:
    return {}


def allow_three_fixes() -> int:
    return 3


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
        check=ignore_change,
        post=post,
        carry_on=ignore_change,
        drop_carry_ons=drop_no_carry_ons,
        carrying_on=carry_on_none,
        awaiting_reply=await_no_reply,
        pause=LimitPause(),
        usage=find_no_usage,
        outages=Outages(),
        announce=ignore_change,
        save=ignore_awaited,
        phase_queued=ignore_awaited,
        phase_opening=ignore_change,
        scenarios=hold_no_scenarios,
        fix_cap=allow_three_fixes,
        running=run_no_scenarios,
        unfinished=find_no_unfinished_runs,
    )
