import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.autopilot import Goal, ScenarioFacts, decide_idle
from orbit.agent.domain.scenarios import WRITTEN_SCENARIO, StoredScenario
from orbit.protocol import APPROVED_SCENARIO, TaskSpec, TaskState, TaskStatus
from tests.scenario_helpers import SCENARIO


def covering(task_id: str) -> StoredScenario:
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status="waiting",
        writing=WRITTEN_SCENARIO,
        needs=(task_id,),
    )
    return StoredScenario(1, scenario)


@pytest.mark.parametrize("status", ["gave_up", "cancelled"])
def test_a_done_goal_whose_scenario_covers_a_task_that_didnt_land_doesnt_wait_forever(
    status: TaskStatus,
) -> None:
    goal = Goal(finished=1, summary="Built.", delivered=("5",))
    board = [TaskState(id="5", task=TaskSpec(prompt="Task 5\n\nDo it."), status=status)]
    facts = ScenarioFacts((covering("5"),), 3)
    assert decide_idle(goal, board, held=facts) is not None
