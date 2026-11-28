"""The auto depth's phase rules: when the session going idle wakes the planner or says the goal
is done, and what the wake-up note and the done notice say."""

import pytest

from orbit.agent.domain.autopilot import (
    FINISH_GOAL_REFUSAL,
    EndedTurn,
    EndGoal,
    Goal,
    Wake,
    arm_goal,
    decide_idle,
    mark_done,
    refuse_finish_goal,
    word_done,
    word_phase,
)
from orbit.protocol import PLANNER, PlannerDepth, TaskSpec, TaskState, TaskStatus

CHECK = (
    "Check the goal against its definition of done: plan the next phase, or call finish_goal if"
    " it's done."
)


def task(task_id: str, status: TaskStatus, reason: str = "") -> TaskState:
    """Task ``task_id``, titled ``Task <id>`` over a second line, at ``status``, ended for
    ``reason``."""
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


def test_the_armed_tasks_ended_wake_the_planner_on_the_phase_and_count_it() -> None:
    tasks = [task("1", "completed"), task("2", "gave_up", "It contradicts itself.")]
    decision = decide_idle(Goal(finished=1, armed=("1", "2")), tasks)
    note = "Phase 2 has finished. Landed: Task 1. Failed: Task 2 (It contradicts itself.). " + CHECK
    assert decision == Wake(note, Goal(finished=2))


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
    note = word_phase(1, failed)
    assert note == f"Phase 1 has finished. Failed: Task 1 (error); Task 2 (Tests failed.). {CHECK}"


def test_the_failed_part_is_left_out_when_nothing_failed() -> None:
    note = word_phase(3, [task("1", "completed"), task("2", "completed")])
    assert note == f"Phase 3 has finished. Landed: Task 1; Task 2. {CHECK}"


def test_arming_adds_the_tasks_each_once_in_order() -> None:
    assert arm_goal(Goal(armed=("1", "2")), ("2", "3")) == Goal(armed=("1", "2", "3"))


def test_a_turn_calling_finish_goal_marks_the_goal_done_and_another_leaves_it() -> None:
    goal = Goal(armed=("1",))
    assert mark_done(goal, EndedTurn(PLANNER, "completed", (), done="Built.")).summary == "Built."
    assert mark_done(goal, EndedTurn(PLANNER, "completed", ())) == goal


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
