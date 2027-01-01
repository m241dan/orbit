from dataclasses import replace

import pytest

from orbit.agent.domain.autopilot import (
    Goal,
    ScenarioFacts,
    StopAuto,
    decide_idle,
    find_stuck_scenarios,
)
from orbit.agent.domain.scenarios import (
    WRITTEN_SCENARIO,
    ScenarioStatus,
    StoredScenario,
    UnrecordedRunReason,
    UnrecordedRuns,
)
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
from orbit.protocol.scenarios import STUCK_RUNS
from tests.scenario_helpers import SCENARIO
from tests.task_clocks import NOW

DONE = Goal(finished=1, summary="Built.", delivered=("1",))


def task(task_id: str, status: TaskStatus = "completed") -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt=f"Task {task_id}\n\nDo it."),
        status=status,
        commit="abc123" if status == "completed" else None,
    )


def side_task(prompt: str, role: str, origin: str, status: TaskStatus) -> TaskState:
    spec = TaskSpec(prompt=prompt, role=role)
    return TaskState(id="9", task=spec, status=status, origin=origin)


def writer(status: TaskStatus) -> TaskState:
    return side_task(
        "Write the hidden scenarios of phase 2", SCENARIO_WRITER, SCENARIO_ORIGIN, status
    )


def approved(
    status: ScenarioStatus = "waiting",
    fix_attempts: int = 1,
    runs: int = STUCK_RUNS,
    reason: UnrecordedRunReason = "killed",
) -> StoredScenario:
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status=status,
        writing=WRITTEN_SCENARIO,
        needs=("1",),
        fix_attempts=fix_attempts,
        unrecorded=UnrecordedRuns(runs, NOW, reason) if runs else None,
    )
    return StoredScenario(1, scenario)


@pytest.mark.parametrize("reason", ["killed", "unprepared", "unconfirmed", "unstarted"])
def test_a_done_goals_scenario_with_stuck_runs_without_a_result_stops_auto_naming_why(
    reason: UnrecordedRunReason,
) -> None:
    facts = ScenarioFacts((approved(reason=reason),), 3, frozenset())
    decision = decide_idle(DONE, [task("1")], held=facts)
    assert isinstance(decision, StopAuto)
    assert decision.outcome == "scenarios_stuck"
    assert decision.stuck == f"S1 ({SCENARIO.title}) gave no result in its last 3 runs"


def test_a_scenario_with_more_runs_without_a_result_names_how_many() -> None:
    found = find_stuck_scenarios([approved(runs=STUCK_RUNS + 2)], [task("1")], 3)
    assert found == ((1, "gave no result in its last 5 runs"),)


def test_fewer_runs_without_a_result_than_stuck_runs_isnt_stuck() -> None:
    assert find_stuck_scenarios([approved(runs=STUCK_RUNS - 1)], [task("1")], 3) == ()


def test_a_scenario_a_run_is_going_or_due_for_holds_the_goal_open_despite_its_runs() -> None:
    facts = ScenarioFacts((approved(),), 3, frozenset({1}))
    assert decide_idle(DONE, [task("1")], held=facts) is None


@pytest.mark.parametrize("status", ["waiting", "failing"])
def test_a_scenario_without_a_run_whose_last_run_finished_isnt_stuck_with_nothing_unsettled(
    status: ScenarioStatus,
) -> None:
    facts = ScenarioFacts((approved(status, fix_attempts=0, runs=0),), 3)
    assert decide_idle(DONE, [task("1")], held=facts) is None


def test_a_scenario_without_a_run_isnt_stuck_while_an_ordinary_task_is_pending() -> None:
    assert find_stuck_scenarios([approved(runs=0)], [task("2", "pending")], 3) == ()


@pytest.mark.parametrize(
    "going",
    [
        writer("pending"),
        writer("running"),
        side_task("Repair hidden scenario S1: A", SCENARIO_WRITER, SCENARIO_ORIGIN, "pending"),
        side_task("Judge hidden scenario S1: A", ARBITER, SCENARIO_ORIGIN, "pending"),
        side_task("Make S1's behaviour hold: A", CODER, SCENARIO_FIX_ORIGIN, "running"),
    ],
)
def test_stuck_runs_without_a_result_arent_stuck_while_a_task_is_going_for_its_scenario(
    going: TaskState,
) -> None:
    assert find_stuck_scenarios([approved()], [going], 3) == ()


def test_stuck_runs_without_a_result_are_stuck_once_the_writer_settled() -> None:
    found = find_stuck_scenarios([approved(reason="unprepared")], [writer("completed")], 3)
    assert found == ((1, "gave no result in its last 3 runs"),)
