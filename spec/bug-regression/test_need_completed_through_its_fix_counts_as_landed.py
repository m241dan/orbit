import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import ALREADY_FIXED
from orbit.agent.domain.scenario_runs import (
    find_ready_scenarios,
    list_landed_tasks,
    list_removed_needs,
)
from orbit.agent.domain.scenarios import WRITTEN_SCENARIO, StoredScenario
from orbit.protocol import APPROVED_SCENARIO, TaskSpec
from tests.scenario_helpers import SCENARIO

NOW = datetime(2026, 12, 29, tzinfo=UTC)


def needing(task_id: str) -> StoredScenario:
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status="waiting",
        writing=WRITTEN_SCENARIO,
        needs=(task_id,),
    )
    return StoredScenario(1, scenario)


def finish_fix(board: TaskBoard, fix: str, landing: str) -> None:
    if landing == "commit":
        board.note_merge(fix, "merged", "abc")
        board.finish(fix, "completed", NOW)
    else:
        board.finish(fix, "completed", NOW, ALREADY_FIXED)


@pytest.mark.parametrize("landing", ["commit", "already_fixed"])
def test_a_scenario_whose_need_completed_through_its_fix_is_ready(landing: str) -> None:
    board = TaskBoard()
    need = board.add(TaskSpec(prompt="Task\n\nDo it."))
    board.finish(need, "unverified", NOW)
    fix = board.add(TaskSpec(prompt="Fix\n\nFix it."), fixes=need)
    finish_fix(board, fix, landing)
    assert board.get(need).status == "completed"
    tasks = board.tasks
    scenarios = (needing(need),)
    ready = find_ready_scenarios(
        scenarios, list_landed_tasks(tasks), list_removed_needs(scenarios, tasks)
    )
    assert ready == scenarios
