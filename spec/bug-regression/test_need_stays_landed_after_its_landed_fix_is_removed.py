from datetime import UTC, datetime

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenario_runs import list_landed_tasks
from orbit.protocol import TaskSpec

NOW = datetime(2026, 12, 30, tzinfo=UTC)


def test_a_need_completed_through_its_landed_fix_stays_landed_once_the_fix_is_removed() -> None:
    board = TaskBoard()
    need = board.add(TaskSpec(prompt="Do it."))
    board.finish(need, "unverified", NOW)
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.note_merge(fix, "merged", "abc")
    board.finish(fix, "completed", NOW)
    assert need in list_landed_tasks(board.tasks)

    board.remove(fix)

    assert need in list_landed_tasks(board.tasks)
