from datetime import UTC, datetime

from orbit.agent.domain.board import TaskBoard
from orbit.protocol import TaskSpec

NOW = datetime(2026, 12, 30, tzinfo=UTC)


def test_a_fix_removed_from_the_board_still_lists_itself_and_the_task_it_fixes() -> None:
    board = TaskBoard()
    need = board.add(TaskSpec(prompt="Do it."))
    board.finish(need, "unverified", NOW)
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(fix, "completed", NOW)
    removed = board.get(fix)

    board.remove(fix)

    assert board.list_fixed(removed) == (fix, need)
