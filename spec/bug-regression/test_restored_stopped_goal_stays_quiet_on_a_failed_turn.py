from datetime import UTC, datetime

from orbit.agent.domain.autopilot import (
    AutoState,
    EndedTurn,
    Goal,
    LeaveDrafts,
    StopAuto,
    end_turn,
    run_goal,
    stop_auto,
)
from orbit.agent.domain.sessions import SessionRecord, load_autopilot, save_autopilot
from orbit.protocol import PLANNER

WHEN = datetime(2027, 1, 1, tzinfo=UTC)


def test_a_failed_turn_after_reopening_a_stopped_goal_stops_auto_no_second_time() -> None:
    stopped = stop_auto("nothing_landed", Goal(finished=3, delivered=("1", "2")), 3)
    record = SessionRecord(
        id="s1",
        name="s1",
        created=WHEN,
        last_active=WHEN,
        autopilot=save_autopilot(AutoState(stopped.goal)),
    )
    goal = run_goal(load_autopilot(record).goal)
    turn = EndedTurn(PLANNER, "error", (), error="Kiro can't reach orbit's tools.")
    decision = end_turn(goal, turn, LeaveDrafts())
    assert not isinstance(decision, StopAuto)
