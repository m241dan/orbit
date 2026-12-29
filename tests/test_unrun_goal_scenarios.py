from dataclasses import replace

import pytest

from orbit.agent.domain.autopilot import (
    Goal,
    ScenarioFacts,
    StopAuto,
    decide_idle,
    find_stuck_scenarios,
)
from orbit.agent.domain.scenarios import WRITTEN_SCENARIO, ScenarioStatus, StoredScenario
from orbit.protocol import (
    APPROVED_SCENARIO,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from tests.scenario_helpers import SCENARIO

UNRUN = "has no run going or due, and no task left that would start one"

DONE = Goal(finished=1, summary="Built.", delivered=("1",))


def task(task_id: str, status: TaskStatus = "completed") -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=f"Task {task_id}\n\nDo it."), status=status)


def writer(status: TaskStatus) -> TaskState:
    spec = TaskSpec(prompt="Write the hidden scenarios of phase 2", role=SCENARIO_WRITER)
    return TaskState(id="9", task=spec, status=status, origin=SCENARIO_ORIGIN)


def approved(status: ScenarioStatus = "waiting") -> StoredScenario:
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status=status,
        writing=WRITTEN_SCENARIO,
        needs=("1",),
        fix_attempts=1,
    )
    return StoredScenario(1, scenario)


@pytest.mark.parametrize("status", ["waiting", "failing"])
def test_a_done_goals_scenario_no_run_or_task_left_can_start_stops_auto(
    status: ScenarioStatus,
) -> None:
    decision = decide_idle(DONE, [task("1")], held=ScenarioFacts((approved(status),), 3))
    assert isinstance(decision, StopAuto)
    assert decision.outcome == "scenarios_stuck"
    assert decision.stuck == f"S1 ({SCENARIO.title}) {UNRUN}"


def test_a_scenario_a_run_is_going_or_due_for_still_holds_the_goal_open() -> None:
    facts = ScenarioFacts((approved(),), 3, frozenset({1}))
    assert decide_idle(DONE, [task("1")], held=facts) is None


@pytest.mark.parametrize("status", ["pending", "running"])
def test_a_scenario_without_a_run_waits_while_a_writer_may_still_start_one(
    status: TaskStatus,
) -> None:
    assert find_stuck_scenarios([approved()], [writer(status)], 3, ()) == ()


def test_a_scenario_without_a_run_after_the_writer_settled_is_stuck() -> None:
    assert find_stuck_scenarios([approved()], [writer("completed")], 3, ()) == ((1, UNRUN),)
