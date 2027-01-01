import json
from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.domain.autopilot import (
    ENDED_GOAL,
    NO_AUTO,
    AutoState,
    CarriedTurns,
    EndedTurn,
    Goal,
    LeaveDrafts,
    StopAuto,
    end_turn,
    hear_message,
    hold_goal,
    run_goal,
    stop_auto,
    stop_goal,
)
from orbit.agent.domain.sessions import (
    SavedAutopilot,
    SessionRecord,
    Unreadable,
    load_autopilot,
    parse_record,
    record_json,
    save_autopilot,
)
from orbit.protocol import PLANNER

WHEN = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def record_with(autopilot: SavedAutopilot | None) -> SessionRecord:
    return SessionRecord(id="s", name="s", created=WHEN, last_active=WHEN, autopilot=autopilot)


def reread(record: SessionRecord) -> SessionRecord:
    read = parse_record(record_json(record))
    assert isinstance(read, SessionRecord)
    return read


def test_no_goal_and_nothing_carried_saves_no_auto_state() -> None:
    assert save_autopilot(NO_AUTO) is None


def test_a_goal_held_or_waiting_on_a_wake_up_with_nothing_else_saves_no_auto_state() -> None:
    goal = hold_goal(Goal(turn="wake_up"))
    assert save_autopilot(AutoState(goal, CarriedTurns(stage="waiting"))) is None


def test_a_restart_keeps_the_phase_count_the_count_toward_the_cap_and_the_armed_tasks() -> None:
    goal = Goal(2, 1, armed=("3", "4"), turn="wake_up")
    carried = CarriedTurns(("5",), "Built.", stage="waiting")
    record = reread(record_with(save_autopilot(AutoState(goal, carried))))
    assert load_autopilot(record) == AutoState(
        Goal(2, 1, armed=("3", "4"), hold="until_run"), CarriedTurns(("5",), "Built.")
    )


def test_a_goal_marked_done_is_saved_and_read_back_done() -> None:
    record = reread(record_with(save_autopilot(AutoState(Goal(1, 1, summary="Built.")))))
    assert load_autopilot(record).goal == Goal(1, 1, summary="Built.", hold="until_run")


def test_a_record_without_auto_state_reads_as_no_goal() -> None:
    assert load_autopilot(record_with(None)) == AutoState(hold_goal(Goal()))


def test_a_record_with_a_negative_phase_count_is_unreadable() -> None:
    data = json.loads(record_json(record_with(SavedAutopilot(finished=1))))
    read = parse_record(json.dumps(data | {"autopilot": {"finished": -1}}))
    assert isinstance(read, Unreadable) and read.reason.startswith("autopilot.finished")


def test_a_restart_keeps_the_tasks_the_goal_delivered() -> None:
    goal = Goal(2, 1, summary="Built.", delivered=("1", "3"))
    record = reread(record_with(save_autopilot(AutoState(goal))))
    assert load_autopilot(record).goal == replace(goal, hold="until_run")


FAILED_TURN = EndedTurn(PLANNER, "error", (), error="Kiro can't reach orbit's tools.")


def restart_and_run(goal: Goal) -> Goal:
    record = reread(record_with(save_autopilot(AutoState(goal))))
    return run_goal(load_autopilot(record).goal)


def test_an_ended_goal_is_saved_as_ended_alone() -> None:
    assert save_autopilot(AutoState(ENDED_GOAL)) == SavedAutopilot(hold="ended")


def test_a_message_after_restarting_a_stopped_goal_lets_a_failed_turn_stop_auto() -> None:
    stopped = stop_auto("nothing_landed", Goal(finished=3, delivered=("1", "2")), 3).goal
    goal = hear_message(restart_and_run(stopped))
    decision = end_turn(goal, FAILED_TURN, LeaveDrafts())
    assert isinstance(decision, StopAuto) and decision.outcome == "planner_failed"


def test_a_live_goal_restarted_becomes_live_once_run() -> None:
    assert restart_and_run(Goal(2, armed=("3",))) == Goal(2, armed=("3",))


def test_a_goal_whose_wake_up_was_stopped_is_held_until_it_runs_once_restarted() -> None:
    assert restart_and_run(stop_goal(Goal(2, armed=("3",)))) == Goal(2)


def test_a_record_without_the_saved_hold_reads_as_a_goal_held_until_it_runs() -> None:
    data = json.loads(record_json(record_with(SavedAutopilot(finished=1))))
    read = parse_record(json.dumps(data | {"autopilot": {"finished": 1}}))
    assert isinstance(read, SessionRecord)
    assert load_autopilot(read).goal == Goal(1, hold="until_run")


def test_a_record_with_an_unknown_saved_hold_is_unreadable() -> None:
    data = json.loads(record_json(record_with(SavedAutopilot(finished=1))))
    read = parse_record(json.dumps(data | {"autopilot": {"hold": "live"}}))
    assert isinstance(read, Unreadable) and read.reason.startswith("autopilot.hold")
