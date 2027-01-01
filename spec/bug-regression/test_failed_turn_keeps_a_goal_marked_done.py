from orbit.agent.domain.autopilot import EndedTurn, Goal, LeaveDrafts, end_turn
from orbit.protocol import PLANNER


def test_a_failed_replies_turn_leaves_a_goal_marked_done_unchanged() -> None:
    goal = Goal(finished=3, summary="Built.", delivered=("1", "2"))
    turn = EndedTurn(PLANNER, "error", (), error="Kiro can't reach orbit's tools.")
    assert end_turn(goal, turn, LeaveDrafts()) == goal
