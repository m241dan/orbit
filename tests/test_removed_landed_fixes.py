from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import ALREADY_FIXED
from orbit.agent.domain.scenario_runs import list_landed_tasks
from orbit.protocol import TaskSpec
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import SCENARIO, ScenarioSetRun

NOW = datetime(2026, 12, 30, tzinfo=UTC)


def board_with_need() -> tuple[TaskBoard, str]:
    board = TaskBoard()
    need = board.add(TaskSpec(prompt="Do it."))
    board.finish(need, "unverified", NOW)
    return board, need


def land_fix(board: TaskBoard, fixes: str) -> str:
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=fixes)
    board.note_merge(fix, "merged", "abc")
    board.finish(fix, "completed", NOW)
    return fix


def test_a_need_completed_through_a_landed_fix_records_the_fix_and_no_commit() -> None:
    board, need = board_with_need()
    fix = land_fix(board, need)

    completed = board.get(need)

    assert (completed.status, completed.commit, completed.landed_fix) == ("completed", None, fix)


def test_a_need_stays_landed_once_its_landed_fix_is_removed() -> None:
    board, need = board_with_need()
    board.remove(land_fix(board, need))

    assert list_landed_tasks(board.tasks) == {need}


def two_level_chain() -> tuple[TaskBoard, str, str, str]:
    board, need = board_with_need()
    middle = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(middle, "unverified", NOW)
    last = board.add(TaskSpec(prompt="Fix the fix."), fixes=middle)
    board.finish(last, "completed", NOW, ALREADY_FIXED)
    return board, need, middle, last


def test_a_need_stays_landed_once_the_already_fixed_end_of_its_chain_is_removed() -> None:
    board, need, middle, last = two_level_chain()
    board.remove(last)

    assert list_landed_tasks(board.tasks) == {need, middle}


def test_a_need_stays_landed_once_the_middle_of_its_landed_chain_is_removed() -> None:
    board, need, middle, last = two_level_chain()
    board.remove(middle)

    assert (board.get(need).landed_fix, list_landed_tasks(board.tasks)) == (
        last,
        frozenset({need, last}),
    )


def test_a_need_completed_before_its_fix_landed_stays_landed_once_that_fix_is_removed() -> None:
    board, need = board_with_need()
    unlanded = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(unlanded, "completed", NOW)
    board.remove(land_fix(board, unlanded))

    assert list_landed_tasks(board.tasks) == {need, unlanded}


def test_a_fix_completed_without_landed_work_leaves_its_need_unlanded_once_removed() -> None:
    board, need = board_with_need()
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(fix, "completed", NOW, "Nothing to change.")
    board.remove(fix)

    assert (board.get(need).landed_fix, list_landed_tasks(board.tasks)) == (None, frozenset())


def test_a_need_whose_fix_gave_up_stays_unlanded_once_the_fix_is_removed() -> None:
    board, need = board_with_need()
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(fix, "gave_up", NOW, "Gave up")
    board.remove(fix)

    assert (board.get(need).landed_fix, list_landed_tasks(board.tasks)) == (None, frozenset())


async def test_a_scenario_needing_a_task_is_ready_once_its_landed_fix_is_removed() -> None:
    board, need = board_with_need()
    board.remove(land_fix(board, need))
    run = ScenarioSetRun(FakeStore(), tuple(board.tasks))
    await run.add(replace(SCENARIO, needs=(need,)))

    assert run.runs.count_ready() == 1


def test_a_task_that_landed_its_own_work_records_no_fix_when_a_fix_of_it_lands() -> None:
    board = TaskBoard()
    need = board.add(TaskSpec(prompt="Do it."))
    board.note_merge(need, "merged", "def")
    board.finish(need, "completed", NOW)
    land_fix(board, need)

    assert board.get(need).landed_fix is None


def complete_fix(board: TaskBoard, fixes: str) -> str:
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=fixes)
    board.finish(fix, "completed", NOW)
    return fix


def test_a_need_stays_landed_once_a_fix_whose_commit_landed_after_it_completed_is_removed() -> None:
    board, need = board_with_need()
    fix = complete_fix(board, need)
    board.note_merge(fix, "merged", "abc")
    board.remove(fix)

    assert (board.get(need).landed_fix, list_landed_tasks(board.tasks)) == (fix, frozenset({need}))


def test_a_chain_stays_landed_once_a_fix_whose_commit_landed_after_it_completed_is_removed() -> (
    None
):
    board, need = board_with_need()
    middle = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(middle, "unverified", NOW)
    last = complete_fix(board, middle)
    board.note_merge(last, "merged", "abc")
    board.remove(last)

    assert (
        board.get(need).landed_fix,
        board.get(middle).landed_fix,
        list_landed_tasks(board.tasks),
    ) == (last, last, frozenset({need, middle}))


def test_a_merge_with_no_commit_records_no_landed_fix_up_the_chain() -> None:
    board, need = board_with_need()
    board.note_merge(complete_fix(board, need), "merged")

    assert board.get(need).landed_fix is None


def test_a_merge_of_a_fix_that_is_not_completed_records_no_landed_fix() -> None:
    board, need = board_with_need()
    board.note_merge(board.add(TaskSpec(prompt="Fix it."), fixes=need), "merged", "abc")

    assert (board.get(need).status, board.get(need).landed_fix) == ("unverified", None)
