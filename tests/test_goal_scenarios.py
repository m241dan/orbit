from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.domain.autopilot import (
    FINISHED_GOAL,
    EndGoal,
    FinishAnswer,
    Goal,
    ScenarioFacts,
    StopAuto,
    Wake,
    arm_goal,
    decide_finish_goal,
    decide_idle,
    find_goal_scenarios,
    find_stuck_scenarios,
    hear_message,
    word_stopped,
)
from orbit.agent.domain.batches import ENDED_UNDONE_STATUSES
from orbit.agent.domain.scenario_runs import FiredRun, ScenarioVersion, find_running_scenarios
from orbit.agent.domain.scenarios import (
    WRITTEN_SCENARIO,
    ScenarioStatus,
    StoredScenario,
)
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    APPROVED_SCENARIO,
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from tests.scenario_helpers import SCENARIO

DONE = Goal(finished=1, summary="Built.", delivered=("1",))


def task(task_id: str, status: TaskStatus = "completed") -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt=f"Task {task_id}\n\nDo it."),
        status=status,
        commit="abc123" if status == "completed" else None,
    )


def side_task(prompt: str, role: str, origin: str, status: TaskStatus = "running") -> TaskState:
    spec = TaskSpec(prompt=prompt, role=role)
    return TaskState(id="9", task=spec, status=status, origin=origin)


def approved(
    scenario_id: int = 1, status: ScenarioStatus = "waiting", **fields: Any
) -> StoredScenario:
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status=status,
        writing=WRITTEN_SCENARIO,
        title=f"Behaviour {scenario_id}",
    )
    return StoredScenario(scenario_id, replace(scenario, **fields))


def held(
    *scenarios: StoredScenario, fix_cap: int = 3, running: frozenset[int] = frozenset()
) -> ScenarioFacts:
    return ScenarioFacts(scenarios, fix_cap, running)


def idle(*tasks: TaskState, facts: ScenarioFacts) -> object:
    return decide_idle(DONE, [task("1"), *tasks], held=facts)


def stuck_notice(*parts: str) -> str:
    return word_stopped("scenarios_stuck", 1, "; ".join(parts))


def test_a_goals_scenarios_are_the_approved_live_ones_needing_a_task_it_delivered() -> None:
    draft = StoredScenario(2, replace(SCENARIO, status="failing"))
    retired = approved(3, "retired")
    elsewhere = approved(4, needs=("7",))
    covering = approved(5, needs=("7", "1"))
    scenarios = (approved(1), draft, retired, elsewhere, covering)
    assert find_goal_scenarios(scenarios, ("1",)) == (approved(1), covering)


def test_a_goal_with_no_scenarios_ends_at_idle_as_before() -> None:
    assert idle(facts=held()) == EndGoal(1, "Built.")


def test_a_late_scenario_holds_the_goal_open_without_a_phase_or_a_wake_up() -> None:
    writer = side_task("Write the hidden scenarios of phase 1", SCENARIO_WRITER, SCENARIO_ORIGIN)
    unwritten = approved(writing="unwritten")
    assert idle(writer, facts=held(unwritten)) is None
    assert idle(facts=held(approved())) is None
    assert idle(facts=held(approved(status="passing"))) == EndGoal(1, "Built.")


def test_a_failing_scenario_holds_the_goal_open_until_its_fix_lands_and_it_passes() -> None:
    assert idle(facts=held(approved(status="failing", fix_attempts=1))) is None
    passing = approved(status="passing", fix_attempts=1)
    assert idle(facts=held(passing)) == EndGoal(1, "Built.")


def test_a_draft_scenario_failing_holds_nothing() -> None:
    draft = StoredScenario(2, replace(SCENARIO, status="failing"))
    assert idle(facts=held(approved(status="passing"), draft)) == EndGoal(1, "Built.")


def test_a_scenario_failing_after_the_cap_of_fixes_stops_auto_naming_it() -> None:
    decision = idle(facts=held(approved(status="failing", fix_attempts=3)))
    assert isinstance(decision, StopAuto)
    assert (decision.outcome, decision.phases) == ("scenarios_stuck", 1)
    assert word_stopped(decision.outcome, decision.phases, decision.stuck) == (
        "Auto stopped: approved scenarios can't pass: S1 (Behaviour 1) still fails after 3 fixes."
        " Send a message to carry on."
    )


def test_the_cap_of_fixes_is_the_one_given() -> None:
    failing = approved(status="failing", fix_attempts=2)
    assert idle(facts=held(failing, fix_cap=3)) is None
    assert isinstance(idle(facts=held(failing, fix_cap=2)), StopAuto)


@pytest.mark.parametrize(
    "going",
    [
        side_task("Judge hidden scenario S1: Behaviour 1", ARBITER, SCENARIO_ORIGIN, "pending"),
        side_task("Make S1's behaviour hold: Behaviour 1", CODER, SCENARIO_FIX_ORIGIN),
    ],
)
def test_a_scenario_at_the_cap_with_an_arbiter_or_fix_going_isnt_stuck(going: TaskState) -> None:
    failing = approved(status="failing", fix_attempts=3)
    assert find_stuck_scenarios([failing], [going], 3) == ()


def test_a_question_waiting_for_the_owner_stops_auto() -> None:
    asked = approved(status="disputed", question="Should a late login be refused?")
    decision = idle(facts=held(asked))
    assert isinstance(decision, StopAuto)
    assert decision.stuck == "S1 (Behaviour 1) waits for your answer"


def test_a_scenario_never_written_with_no_writer_going_stops_auto() -> None:
    decision = idle(facts=held(approved(writing="unwritten")))
    assert isinstance(decision, StopAuto) and decision.stuck == "S1 (Behaviour 1) was never written"


def test_a_scenario_written_three_times_that_cant_pass_stops_auto_unless_repaired() -> None:
    capped = approved(write_attempts=3)
    repairing = side_task(
        "Repair hidden scenario S1: Behaviour 1", SCENARIO_WRITER, SCENARIO_ORIGIN, "pending"
    )
    assert find_stuck_scenarios([capped], [], 3) == ((1, "couldn't be written in 3 tries"),)
    assert find_stuck_scenarios([capped], [repairing], 3) == ()


UNLANDED = [task("5", status) for status in sorted(ENDED_UNDONE_STATUSES)] + [
    TaskState(id="5", task=TaskSpec(prompt="Task 5"), status="completed")
]


@pytest.mark.parametrize("unlanded", UNLANDED)
def test_a_done_goal_whose_scenario_covers_a_task_that_didnt_land_stops_auto_naming_both(
    unlanded: TaskState,
) -> None:
    goal = Goal(finished=1, summary="Built.", delivered=("5",))
    decision = decide_idle(goal, [unlanded], held=held(approved(needs=("5",))))
    assert isinstance(decision, StopAuto)
    assert decision.outcome == "scenarios_stuck"
    assert decision.stuck == "S1 (Behaviour 1) covers task 5, which didn't land"


def test_a_need_that_didnt_land_is_named_before_any_other_reason() -> None:
    asked = approved(needs=("5",), question="Which?", writing="unwritten")
    found = find_stuck_scenarios([asked], [task("5", "gave_up")], 3)
    assert found == ((1, "covers task 5, which didn't land"),)


@pytest.mark.parametrize("status", ["running", "completed"])
def test_a_done_goal_whose_scenario_covers_a_task_unsettled_or_landed_waits(
    status: TaskStatus,
) -> None:
    goal = Goal(finished=1, summary="Built.", delivered=("5",))
    facts = held(approved(needs=("5",)), running=frozenset())
    assert decide_idle(goal, [task("5", status)], held=facts) is None


def test_a_scenario_a_run_is_going_for_isnt_stuck_yet() -> None:
    capped = approved(write_attempts=3)
    assert idle(facts=held(capped, running=frozenset({1}))) is None


def test_the_stop_names_every_stuck_scenario_and_keeps_what_the_goal_delivered() -> None:
    asked = approved(2, "disputed", question="Which?")
    decision = idle(facts=held(approved(status="failing", fix_attempts=3), asked))
    assert isinstance(decision, StopAuto)
    assert decision.stuck == (
        "S1 (Behaviour 1) still fails after 3 fixes; S2 (Behaviour 2) waits for your answer"
    )
    assert decision.goal == Goal(finished=1, delivered=("1",), hold="ended")


def test_a_goal_stopped_on_its_scenarios_is_carried_on_by_a_message_keeping_its_tasks() -> None:
    decision = idle(facts=held(approved(writing="unwritten")))
    assert isinstance(decision, StopAuto)
    assert hear_message(decision.goal).delivered == ("1",)


def test_a_stuck_stop_is_put_in_words() -> None:
    assert stuck_notice("S1 (Behaviour 1) was never written") == (
        "Auto stopped: approved scenarios can't pass: S1 (Behaviour 1) was never written."
        " Send a message to carry on."
    )


def test_the_tasks_delivered_build_up_across_phases_and_a_message_after_done_clears_them() -> None:
    first = arm_goal(Goal(), ["1", "2"])
    woken = decide_idle(first, [task("1"), task("2")])
    assert isinstance(woken, Wake)
    second = arm_goal(woken.goal, ["3"])
    assert (second.armed, second.delivered) == (("3",), ("1", "2", "3"))
    assert hear_message(replace(second, summary="Built.")) == Goal()


def test_finishing_a_goal_with_no_scenarios_is_marked_done_as_before() -> None:
    assert decide_finish_goal(("1",), (), [task("1")]) == FINISHED_GOAL
    assert FinishAnswer("Marked the goal done.", "done") == FINISHED_GOAL


@pytest.mark.parametrize(
    "unlanded",
    [
        *(task("1", status) for status in ("error", "gave_up", "unverified", "cancelled")),
        TaskState(id="1", task=TaskSpec(prompt="Task 1"), status="completed"),
    ],
)
def test_finishing_while_a_scenario_covers_a_task_that_didnt_land_is_refused(
    unlanded: TaskState,
) -> None:
    answer = decide_finish_goal(("1",), (approved(),), [unlanded])
    assert answer == FinishAnswer(
        "S1 covers task 1, which didn't land; deal with that task before finishing the goal.",
        "refused",
    )


def test_a_draft_covering_a_task_that_didnt_land_refuses_nothing() -> None:
    draft = StoredScenario(1, SCENARIO)
    assert decide_finish_goal(("1",), (draft,), [task("1", "gave_up")]) == FINISHED_GOAL


def test_finishing_names_the_approved_scenarios_that_hold_the_goal_open() -> None:
    scenarios = (approved(1), approved(2, "passing"), approved(3, "failing"))
    answer = decide_finish_goal(("1",), scenarios, [task("1")])
    assert answer == FinishAnswer(
        "Marked the goal done. Orbit keeps it open until these approved scenarios pass:"
        " S1 (Behaviour 1), S3 (Behaviour 3).",
        "done",
    )


def version(seed: int) -> ScenarioVersion:
    return ScenarioVersion(1, "Behaviour", "Given.", ("pytest",), seed)


def test_the_scenarios_running_are_those_of_the_run_going_or_due() -> None:
    going = (VerificationStep(name="S1", command=("pytest",)),)
    due = (VerificationStep(name="S2", command=("pytest",)),)
    replaced = (VerificationStep(name="S3", command=("pytest",)),)
    held_runs = (
        FiredRun(replaced, {"S3": version(3)}),
        FiredRun(going, {"S1": version(1)}),
        FiredRun(due, {"S2": version(2), "check": version(4)}),
    )
    assert find_running_scenarios(held_runs, [going, due]) == {1, 2}
