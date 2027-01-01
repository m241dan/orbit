from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.autopilot import (
    ENDED_GOAL,
    AutoState,
    EndedTurn,
    Goal,
    LeaveDrafts,
    end_turn,
    hold_goal,
    run_goal,
    stop_auto,
)
from orbit.agent.domain.sessions import (
    SessionRecord,
    load_autopilot,
    parse_record,
    record_json,
    save_autopilot,
)
from orbit.protocol import PLANNER

WHEN = datetime(2027, 1, 1, tzinfo=UTC)

FAILED_TURN = EndedTurn(PLANNER, "error", (), error="Kiro can't reach orbit's tools.")

ENDED_GOALS = [
    stop_auto("nothing_landed", Goal(finished=3, delivered=("1", "2")), 3).goal,
    stop_auto("planned_nothing", Goal(), 0).goal,
    ENDED_GOAL,
]

ENDINGS = ["stopped", "stopped_at_once", "done"]


def restart_and_run(goal: Goal) -> Goal:
    saved = save_autopilot(AutoState(goal))
    record = SessionRecord(id="s", name="s", created=WHEN, last_active=WHEN, autopilot=saved)
    read = parse_record(record_json(record))
    assert isinstance(read, SessionRecord)
    return run_goal(load_autopilot(read).goal)


@pytest.mark.parametrize("ended", ENDED_GOALS, ids=ENDINGS)
def test_an_ended_goal_restarted_and_run_stays_ended(ended: Goal) -> None:
    assert restart_and_run(ended) == ended


@pytest.mark.parametrize("ended", ENDED_GOALS, ids=ENDINGS)
def test_a_failed_turn_after_restarting_an_ended_goal_leaves_it_unchanged(ended: Goal) -> None:
    goal = restart_and_run(ended)
    assert end_turn(goal, FAILED_TURN, LeaveDrafts()) == goal


def test_an_ended_goal_is_saved_even_with_nothing_else_to_save() -> None:
    assert save_autopilot(AutoState(ENDED_GOAL)) is not None


def test_holding_an_ended_goal_keeps_it_ended_through_a_run() -> None:
    ended = replace(ENDED_GOAL, finished=2, turn="wake_up")
    assert run_goal(hold_goal(ended)) == replace(ENDED_GOAL, finished=2)
