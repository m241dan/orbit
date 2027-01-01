import pytest

from orbit.agent.domain.autopilot import (
    AutoDecision,
    EndedTurn,
    Goal,
    LeaveDrafts,
    StopOutcome,
    end_turn,
    stop_auto,
)
from orbit.protocol import PLANNER

FAILED = EndedTurn(PLANNER, "error", (), error="It crashed.")


@pytest.mark.parametrize(
    ("proposed", "error", "decision"),
    [
        ((), "Kiro can't reach orbit's tools.", LeaveDrafts()),
        ((), "", LeaveDrafts()),
        (("3",), "It crashed.", LeaveDrafts("Not accepted.")),
    ],
)
def test_a_turn_failing_on_a_goal_marked_done_leaves_the_goal_unchanged(
    proposed: tuple[str, ...], error: str, decision: AutoDecision
) -> None:
    goal = Goal(finished=3, summary="Built.", delivered=("1", "2"))
    turn = EndedTurn(PLANNER, "error", proposed, error=error)
    assert end_turn(goal, turn, decision) == goal


@pytest.mark.parametrize(
    "outcome",
    ["phase_cap", "nothing_landed", "planned_nothing", "scenarios_stuck", "planner_failed"],
)
def test_a_turn_failing_after_auto_stopped_doesnt_stop_it_again(outcome: StopOutcome) -> None:
    goal = Goal(finished=2, in_a_row=2, armed=("1",), delivered=("1",))
    stopped = stop_auto(outcome, goal, 3).goal
    assert end_turn(stopped, FAILED, LeaveDrafts()) == stopped
