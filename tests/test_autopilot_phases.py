from dataclasses import replace
from typing import get_args

import pytest

from orbit.agent.domain.autopilot import (
    ENDED_GOAL,
    FINISH_GOAL_REFUSAL,
    LONGEST_PLANNER_FAILURE,
    MAX_PHASES,
    NO_CARRIED,
    UNSAID_PLANNER_FAILURE,
    AcceptDrafts,
    AutoDecision,
    AutoState,
    CarriedTurns,
    CarryOn,
    EndedTurn,
    EndGoal,
    Goal,
    LeaveDrafts,
    ScenarioFacts,
    StopAuto,
    StopOutcome,
    Wake,
    arm_goal,
    count_phases,
    decide_idle,
    disarm_goal,
    end_turn,
    hear_message,
    hold_goal,
    is_opening_phase,
    mark_done,
    refuse_finish_goal,
    reopen_auto,
    run_goal,
    stop_auto,
    stop_goal,
    word_done,
    word_phase,
    word_planner_failure,
    word_stopped,
    word_waiting_work,
)
from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.usage_limits import RuntimeStop
from orbit.protocol import (
    AUTO_NOTHING_LANDED,
    AUTO_PHASE_CAP,
    AUTO_PLANNED_NOTHING,
    AUTO_PLANNER_FAILED,
    AUTO_SCENARIOS_STUCK,
    PLANNER,
    SCENARIO_WRITER,
    PlannerDepth,
    TaskSpec,
    TaskState,
    TaskStatus,
)

CHECK = (
    "Check the goal against its definition of done: plan the next phase, or call finish_goal if"
    " it's done."
)


def task(task_id: str, status: TaskStatus, reason: str = "") -> TaskState:
    spec = TaskSpec(prompt=f"Task {task_id}\nIn detail.")
    return TaskState(id=task_id, task=spec, status=status, reason=reason)


def test_nothing_armed_and_no_goal_done_does_nothing() -> None:
    assert decide_idle(Goal(), [task("1", "completed")]) is None


def test_a_task_still_waiting_keeps_the_wake_up_waiting() -> None:
    goal = Goal(armed=("1", "2"))
    for status in ("pending", "running", "verifying"):
        assert decide_idle(goal, [task("1", "completed"), task("2", status)]) is None


def test_a_task_waiting_that_wasnt_armed_keeps_the_wake_up_waiting() -> None:
    goal = Goal(armed=("1",))
    assert decide_idle(goal, [task("1", "completed"), task("3", "pending")]) is None


def test_a_scenario_writers_task_still_waiting_keeps_no_wake_up_waiting() -> None:
    writer = TaskState(
        id="3", task=TaskSpec(prompt="Write", role=SCENARIO_WRITER), status="running"
    )
    decision = decide_idle(Goal(armed=("1",)), [task("1", "completed"), writer])
    assert isinstance(decision, Wake)
    assert decision.note == f"Phase 1 has finished. Landed: Task 1. {CHECK}"


def test_the_phase_count_takes_in_the_phase_armed() -> None:
    assert (count_phases(Goal(finished=2)), count_phases(Goal(finished=2, armed=("1",)))) == (2, 3)


def test_the_armed_tasks_ended_wake_the_planner_on_the_phase_and_count_it() -> None:
    tasks = [task("1", "completed"), task("2", "gave_up", "It contradicts itself.")]
    decision = decide_idle(Goal(finished=1, armed=("1", "2")), tasks)
    note = "Phase 2 has finished. Landed: Task 1. Failed: Task 2 (It contradicts itself.). " + CHECK
    assert decision == Wake(note, Goal(finished=2, in_a_row=1, turn="wake_up"))


def test_the_note_names_only_the_armed_tasks_and_skips_those_removed() -> None:
    tasks = [task("1", "completed"), task("3", "completed")]
    decision = decide_idle(Goal(armed=("1", "2")), tasks)
    assert isinstance(decision, Wake)
    assert decision.note == f"Phase 1 has finished. Landed: Task 1. {CHECK}"


def test_a_goal_marked_done_ends_counting_the_phase_its_armed_tasks_make() -> None:
    goal = Goal(finished=1, armed=("1",), summary="Built.")
    assert decide_idle(goal, [task("1", "completed")]) == EndGoal(2, "Built.")


def test_a_goal_marked_done_with_nothing_armed_ends_after_the_phases_finished() -> None:
    assert decide_idle(Goal(finished=2, summary="Built."), []) == EndGoal(2, "Built.")


def test_the_landed_part_is_left_out_when_nothing_landed() -> None:
    failed = [task("1", "error"), task("2", "unverified", "Tests failed.")]
    note = word_phase(1, failed, ())
    assert note == f"Phase 1 has finished. Failed: Task 1 (error); Task 2 (Tests failed.). {CHECK}"


def test_the_failed_part_is_left_out_when_nothing_failed() -> None:
    note = word_phase(3, [task("1", "completed"), task("2", "completed")], ())
    assert note == f"Phase 3 has finished. Landed: Task 1; Task 2. {CHECK}"


def test_a_completed_task_waiting_to_merge_is_listed_apart_from_the_landed() -> None:
    tasks = [task("1", "completed"), task("2", "completed"), task("3", "error")]
    note = word_phase(2, tasks, frozenset({"2"}))
    parts = "Landed: Task 1. Waiting to merge: Task 2. Failed: Task 3 (error)."
    assert note == f"Phase 2 has finished. {parts} {CHECK}"


def test_the_landed_part_is_left_out_when_every_completed_task_waits_to_merge() -> None:
    note = word_phase(1, [task("1", "completed")], {"1"})
    assert note == f"Phase 1 has finished. Waiting to merge: Task 1. {CHECK}"


def test_the_wake_up_lists_the_work_the_idle_facts_say_waits_to_merge() -> None:
    facts = ScenarioFacts((), 0, waiting=frozenset({"1"}))
    decision = decide_idle(
        Goal(armed=("1", "2")), [task("1", "completed"), task("2", "completed")], held=facts
    )
    assert isinstance(decision, Wake)
    assert "Landed: Task 2. Waiting to merge: Task 1." in decision.note


def test_the_waiting_work_line_names_each_task_by_id_and_title() -> None:
    line = word_waiting_work([task("4", "completed"), task("5", "completed")])
    assert line == (
        "Your checkout holds work waiting to merge, completed on the board but not landed yet:"
        " task 4, Task 4; task 5, Task 5."
    )


def test_the_wake_up_note_names_tasks_by_their_first_non_blank_line_stripped() -> None:
    spec = TaskSpec(prompt="\n  Fix the parser  \nmore")
    landed = TaskState(id="1", task=spec, status="completed")
    failed = TaskState(id="2", task=spec, status="error", reason="Tests failed.")
    note = word_phase(1, [landed, failed], ())
    parts = "Landed: Fix the parser. Failed: Fix the parser (Tests failed.)."
    assert note == f"Phase 1 has finished. {parts} {CHECK}"


def test_the_stop_outcomes_are_the_protocols_auto_stop_outcomes() -> None:
    stops = {
        AUTO_PHASE_CAP,
        AUTO_NOTHING_LANDED,
        AUTO_PLANNED_NOTHING,
        AUTO_SCENARIOS_STUCK,
        AUTO_PLANNER_FAILED,
    }
    assert set(get_args(StopOutcome)) == stops


def test_a_held_goal_wakes_nothing_and_ends_nothing_until_the_session_runs() -> None:
    for goal in (Goal(1, 1, armed=("1",)), Goal(1, summary="Built.")):
        assert decide_idle(hold_goal(goal), [task("1", "completed")]) is None


def test_a_held_goal_once_run_again_wakes_the_planner_as_it_would_have() -> None:
    goal = run_goal(hold_goal(Goal(1, 1, armed=("1",))))
    decision = decide_idle(goal, [task("1", "completed")])
    assert isinstance(decision, Wake) and decision.goal == Goal(2, 2, turn="wake_up")


def test_holding_the_goal_awaits_no_wake_up_turn() -> None:
    goal = hold_goal(Goal(1, armed=("1",), turn="wake_up"))
    assert goal == Goal(1, armed=("1",), hold="until_run")


def test_holding_a_goal_whose_wake_up_was_stopped_holds_it_until_the_session_runs() -> None:
    assert hold_goal(stop_goal(Goal(1, armed=("1",)))) == Goal(1, hold="until_run")


def test_arming_tasks_releases_a_held_goal_and_arming_none_keeps_it_held() -> None:
    held = hold_goal(Goal(1, armed=("1",)))
    assert arm_goal(held, ["2"]) == Goal(1, armed=("1", "2"), delivered=("2",))
    assert arm_goal(held, []) == held


def test_reopening_holds_the_goal_and_carries_nothing_on() -> None:
    carried = CarriedTurns(("2",), "Built.", stage="waiting")
    reopened = reopen_auto(AutoState(Goal(1, armed=("1",)), carried))
    assert reopened == AutoState(hold_goal(Goal(1, armed=("1",))), CarriedTurns(("2",), "Built."))


def test_arming_adds_the_tasks_each_once_in_order() -> None:
    goal = Goal(armed=("1", "2"), delivered=("1", "2"))
    assert arm_goal(goal, ("2", "3")) == Goal(armed=("1", "2", "3"), delivered=("1", "2", "3"))


def test_disarming_clears_the_armed_tasks_and_keeps_the_phases_and_summary() -> None:
    goal = Goal(finished=4, armed=("1", "2"), summary="Built.")
    assert disarm_goal(goal) == Goal(finished=4, summary="Built.")


def test_stopping_the_goal_disarms_it_and_arms_nothing_accepted_after() -> None:
    stopped = stop_goal(Goal(finished=4, armed=("1",), summary="Built."))
    assert arm_goal(stopped, ["2"]) == Goal(finished=4, summary="Built.", hold="until_message")


@pytest.mark.parametrize(
    ("goal", "accepted", "opening"),
    [
        (Goal(1), ["2"], True),
        (Goal(1, armed=("1",)), ["2"], False),
        (hold_goal(Goal(1, armed=("1",))), ["2"], False),
        (disarm_goal(Goal(1, armed=("1",))), ["2"], True),
        (stop_goal(Goal(1, armed=("1",))), ["2"], False),
        (Goal(1), [], False),
    ],
)
def test_an_accept_opens_a_phase_only_when_it_arms_a_goal_armed_with_nothing(
    goal: Goal, accepted: list[str], opening: bool
) -> None:
    assert is_opening_phase(goal, arm_goal(goal, accepted)) is opening


def test_a_stopped_goal_stays_held_as_the_session_runs() -> None:
    stopped = stop_goal(Goal(1))
    assert run_goal(stopped) == stopped


def test_a_stopped_goal_is_armed_again_once_the_planner_hears_a_message() -> None:
    released = hear_message(stop_goal(Goal(1, in_a_row=1, armed=("1",))))
    assert arm_goal(released, ["2"]) == Goal(1, armed=("2",), delivered=("2",))


def test_a_message_leaves_a_goal_held_until_the_session_runs_held() -> None:
    held = hold_goal(Goal(1, armed=("1",)))
    assert hear_message(held) == held


LIMITED = RuntimeStop("claude", Failure("usage_limit"), "Claude")


HELD = CarriedTurns(("2",), "Built.")


@pytest.mark.parametrize(
    ("goal", "turn", "decision", "carried", "marked"),
    [
        (
            Goal(armed=("1",)),
            EndedTurn(PLANNER, "completed", (), done="Built."),
            LeaveDrafts(),
            NO_CARRIED,
            Goal(armed=("1",), summary="Built."),
        ),
        (
            Goal(armed=("1",)),
            EndedTurn(PLANNER, "completed", ("2",), done="Built."),
            AcceptDrafts(("2",)),
            NO_CARRIED,
            Goal(armed=("1",), summary="Built."),
        ),
        (
            Goal(armed=("1",)),
            EndedTurn(PLANNER, "completed", ()),
            LeaveDrafts(),
            NO_CARRIED,
            Goal(armed=("1",)),
        ),
        (
            Goal(),
            EndedTurn(PLANNER, "error", ("2",), stop=LIMITED, done="Built."),
            CarryOn(LIMITED, ("2",)),
            NO_CARRIED,
            Goal(),
        ),
        (
            Goal(),
            EndedTurn(PLANNER, "error", (), stop=LIMITED),
            CarryOn(LIMITED, ("2",)),
            HELD,
            Goal(),
        ),
        (
            Goal(),
            EndedTurn(PLANNER, "completed", ()),
            AcceptDrafts(("2",)),
            HELD,
            Goal(summary="Built."),
        ),
        (
            Goal(),
            EndedTurn(PLANNER, "completed", (), done="Rebuilt."),
            AcceptDrafts(("2",)),
            HELD,
            Goal(summary="Rebuilt."),
        ),
        (Goal(), EndedTurn(PLANNER, "cancelled", ()), LeaveDrafts("Not accepted."), HELD, Goal()),
        (
            Goal(),
            EndedTurn(PLANNER, "cancelled", (), done="Built."),
            LeaveDrafts(),
            NO_CARRIED,
            Goal(),
        ),
        (
            Goal(),
            EndedTurn(PLANNER, "error", ("2",), done="Built."),
            LeaveDrafts(),
            NO_CARRIED,
            Goal(),
        ),
    ],
)
def test_only_a_turn_that_completed_marks_the_goal_done_with_its_or_the_carried_summary(
    goal: Goal, turn: EndedTurn, decision: AutoDecision, carried: CarriedTurns, marked: Goal
) -> None:
    assert mark_done(goal, turn, decision, carried) == marked


def test_nothing_is_decided_while_a_cut_off_turn_waits_to_carry_on() -> None:
    goal = Goal(armed=("1",), summary="Built.")
    waiting = CarriedTurns(stage="waiting")
    assert decide_idle(goal, [task("1", "completed")], waiting) is None
    assert decide_idle(Goal(armed=("1",)), [task("1", "completed")], waiting) is None
    assert decide_idle(Goal(armed=("1",)), [task("1", "completed")], NO_CARRIED, True) is None


def test_a_carried_turn_whose_carry_on_was_dropped_doesnt_hold_the_decision() -> None:
    carried = CarriedTurns(("2",), "Built.")
    decision = decide_idle(Goal(armed=("1",)), [task("1", "completed")], carried, False)
    assert isinstance(decision, Wake)


@pytest.mark.parametrize(
    ("phases", "summary", "said"),
    [
        (1, "Built.", "Auto: the goal is done after 1 phase. Built."),
        (3, "Built.", "Auto: the goal is done after 3 phases. Built."),
        (2, "", "Auto: the goal is done after 2 phases."),
    ],
)
def test_the_done_notice_counts_the_phases_and_carries_the_summary(
    phases: int, summary: str, said: str
) -> None:
    assert word_done(phases, summary) == said


@pytest.mark.parametrize(
    ("role", "depth", "refusal"),
    [
        (PLANNER, "auto", None),
        (PLANNER, "behaviour", FINISH_GOAL_REFUSAL),
        (PLANNER, "autonomous", FINISH_GOAL_REFUSAL),
        ("architect", "auto", FINISH_GOAL_REFUSAL),
    ],
)
def test_finish_goal_works_only_for_the_planner_at_auto(
    role: str, depth: PlannerDepth, refusal: str | None
) -> None:
    assert refuse_finish_goal(role, depth) == refusal


def test_the_finish_goal_refusal_says_who_it_works_for() -> None:
    assert FINISH_GOAL_REFUSAL == "finish_goal works only for the planner at the auto depth."


def test_the_phase_caps_idle_in_a_row_stops_auto_instead_of_waking() -> None:
    goal = Goal(finished=12, in_a_row=MAX_PHASES - 1, armed=("1",))
    decision = decide_idle(goal, [task("1", "completed")])
    assert decision == StopAuto("phase_cap", 13, Goal(finished=13, hold="ended"))


def test_a_phase_short_of_the_cap_wakes_the_planner() -> None:
    goal = Goal(finished=12, in_a_row=MAX_PHASES - 2, armed=("1",))
    decision = decide_idle(goal, [task("1", "completed")])
    assert isinstance(decision, Wake)
    assert decision.goal == Goal(finished=13, in_a_row=MAX_PHASES - 1, turn="wake_up")


@pytest.mark.parametrize("status", ["gave_up", "unverified", "error", "cancelled"])
def test_a_phase_whose_tasks_all_failed_to_land_stops_auto(status: TaskStatus) -> None:
    goal = Goal(finished=2, in_a_row=2, armed=("1", "2"))
    decision = decide_idle(goal, [task("1", status), task("2", "gave_up")])
    assert decision == StopAuto("nothing_landed", 3, Goal(finished=3, hold="ended"))


def test_a_phase_with_one_task_landed_and_one_failed_wakes_the_planner() -> None:
    decision = decide_idle(Goal(armed=("1", "2")), [task("1", "completed"), task("2", "error")])
    assert isinstance(decision, Wake)


def test_a_phase_whose_tasks_were_all_removed_wakes_the_planner() -> None:
    assert isinstance(decide_idle(Goal(armed=("1",)), []), Wake)


def test_a_goal_marked_done_ends_even_if_its_phase_landed_nothing() -> None:
    goal = Goal(in_a_row=MAX_PHASES - 1, armed=("1",), summary="Built.")
    assert decide_idle(goal, [task("1", "gave_up")]) == EndGoal(1, "Built.")


def test_a_message_resets_the_phases_in_a_row_and_the_wake_up_awaited() -> None:
    goal = Goal(finished=6, in_a_row=6, armed=("1",), turn="wake_up")
    assert hear_message(goal) == Goal(finished=6, armed=("1",))


def test_a_message_after_the_goal_was_marked_done_starts_a_new_goal() -> None:
    assert hear_message(Goal(finished=3, in_a_row=3, summary="Built.")) == Goal()


@pytest.mark.parametrize(
    ("turn", "decision", "ended"),
    [
        (
            EndedTurn(PLANNER, "completed", ()),
            LeaveDrafts(),
            StopAuto("planned_nothing", 4, Goal(finished=4, hold="ended")),
        ),
        (
            EndedTurn(PLANNER, "completed", ("1",)),
            AcceptDrafts(("1",)),
            Goal(finished=4, in_a_row=2),
        ),
        (
            EndedTurn(PLANNER, "cancelled", ()),
            LeaveDrafts(),
            Goal(finished=4, in_a_row=2),
        ),
    ],
)
def test_a_wake_up_turn_that_plans_nothing_stops_auto_and_another_ends_the_wait(
    turn: EndedTurn, decision: AutoDecision, ended: Goal | StopAuto
) -> None:
    goal = Goal(finished=4, in_a_row=2, turn="wake_up")
    assert end_turn(goal, turn, decision) == ended


def test_a_wake_up_turn_marking_the_goal_done_with_no_drafts_doesnt_stop() -> None:
    goal = Goal(finished=4, summary="Built.", turn="wake_up")
    ended = end_turn(goal, EndedTurn(PLANNER, "completed", (), done="Built."), LeaveDrafts())
    assert ended == Goal(finished=4, summary="Built.")


def test_a_wake_up_turn_awaiting_a_reply_leaves_the_goal_to_the_turn_hearing_it() -> None:
    goal = Goal(finished=4, turn="wake_up")
    turn = EndedTurn(PLANNER, "completed", ())
    assert end_turn(goal, turn, LeaveDrafts(), awaiting_reply=True) == goal


def test_a_wake_up_turn_with_drafts_ends_the_wait_though_it_awaits_a_reply() -> None:
    goal = Goal(finished=4, turn="wake_up")
    turn = EndedTurn(PLANNER, "completed", ("1",))
    ended = end_turn(goal, turn, AcceptDrafts(("1",)), awaiting_reply=True)
    assert ended == Goal(finished=4)


def test_a_prompted_turn_with_no_drafts_doesnt_stop() -> None:
    goal = Goal(finished=4, in_a_row=2)
    assert end_turn(goal, EndedTurn(PLANNER, "completed", ()), LeaveDrafts()) == goal


def test_a_wake_up_turn_cut_off_and_carrying_on_leaves_the_goal_waiting_on_it() -> None:
    goal = Goal(finished=4, turn="wake_up")
    turn = EndedTurn(PLANNER, "error", (), stop=LIMITED)
    assert end_turn(goal, turn, CarryOn(LIMITED, ())) == goal


@pytest.mark.parametrize(
    "goal",
    [
        Goal(finished=4, in_a_row=2, turn="wake_up"),
        Goal(finished=4, armed=("1",), delivered=("1",)),
        Goal(),
        hold_goal(Goal(finished=2)),
        stop_goal(Goal(finished=2)),
    ],
)
def test_a_turn_failing_without_a_stop_stops_auto_with_its_error(goal: Goal) -> None:
    turn = EndedTurn(PLANNER, "error", ("2",), error="It crashed.")
    phases = count_phases(goal)
    kept = Goal(finished=phases, delivered=goal.delivered, hold="ended")
    expected = StopAuto("planner_failed", phases, kept, reason="It crashed.")
    assert end_turn(goal, turn, LeaveDrafts("Not accepted.")) == expected


@pytest.mark.parametrize(
    "goal",
    [
        Goal(finished=3, hold="ended"),
        replace(ENDED_GOAL, finished=2, delivered=("1",)),
        ENDED_GOAL,
    ],
)
def test_a_turn_failing_on_an_ended_goal_leaves_it_unchanged(goal: Goal) -> None:
    turn = EndedTurn(PLANNER, "error", (), error="It crashed.")
    assert end_turn(goal, turn, LeaveDrafts()) == goal


def test_each_stop_leaves_the_goal_ended() -> None:
    goal = Goal(finished=2, in_a_row=2, armed=("1",), delivered=("1",), turn="wake_up")
    stop = stop_auto("phase_cap", goal, 3)
    assert stop.goal == Goal(finished=3, delivered=("1",), hold="ended")


def test_a_message_revives_an_ended_goal() -> None:
    ended = Goal(finished=3, in_a_row=3, delivered=("1",), hold="ended")
    assert hear_message(ended) == Goal(finished=3, delivered=("1",))


def test_an_ended_goal_is_armed_again_by_the_drafts_a_turn_accepts() -> None:
    ended = Goal(finished=3, hold="ended")
    assert arm_goal(ended, ["2"]) == Goal(finished=3, armed=("2",), delivered=("2",))
    assert arm_goal(ended, []) == ended


def test_a_turn_marking_an_ended_goal_done_revives_it_to_end_as_done() -> None:
    turn = EndedTurn(PLANNER, "completed", (), done="Built.")
    marked = mark_done(Goal(finished=3, hold="ended"), turn, LeaveDrafts(), NO_CARRIED)
    assert marked == Goal(finished=3, summary="Built.")
    assert decide_idle(marked, []) == EndGoal(3, "Built.")


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ("It crashed.", "It crashed."),
        ("  Line one\nline two\x07  ", "Line one line two"),
        ("", UNSAID_PLANNER_FAILURE),
        ("x" * (LONGEST_PLANNER_FAILURE * 2), "x" * (LONGEST_PLANNER_FAILURE - 1) + "…"),
        (
            "failed: Bearer made-up-token-1234 refused",
            "failed: Bearer [redacted:bearer-token] refused",
        ),
        ("key sk-ant-madeuptoken123 leaked", "key [redacted:anthropic-key] leaked"),
    ],
)
def test_a_failed_turns_reason_is_its_error_cleaned_and_cut(error: str, reason: str) -> None:
    assert word_planner_failure(error) == reason


def test_a_failure_stop_notice_gives_the_reason() -> None:
    said = word_stopped("planner_failed", 2, reason="It crashed.")
    assert said == (
        "Auto stopped: the planner's turn failed (It crashed.). Send a message to carry on."
    )


@pytest.mark.parametrize(
    ("outcome", "phases", "said"),
    [
        (
            "phase_cap",
            10,
            "Auto stopped after 10 phases without a message from you; send one to carry on.",
        ),
        ("nothing_landed", 3, "Auto stopped: phase 3 landed nothing; send a message to carry on."),
        (
            "planned_nothing",
            4,
            "Auto stopped: the planner planned nothing more without saying the goal is done.",
        ),
    ],
)
def test_each_stop_notice_names_why(outcome: StopOutcome, phases: int, said: str) -> None:
    assert word_stopped(outcome, phases) == said


def test_the_phase_cap_is_ten() -> None:
    assert MAX_PHASES == 10
