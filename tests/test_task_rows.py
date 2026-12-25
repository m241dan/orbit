import random
from collections.abc import Callable

import pytest

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.task_rows import NO_ROWS, TaskRow, TaskRows, merge_rows
from orbit.protocol import TaskListChanged, TaskSpec, TaskState, Usage, apply_list_change
from tests.task_clocks import NOW
from tests.task_rows_helpers import rows_applied

ONE = TaskSpec(prompt="one")

Operation = Callable[[TaskBoard], object]


def three_tasks() -> TaskBoard:
    board = TaskBoard()
    for _ in range(3):
        board.add(ONE)
    board.take_changes()
    return board


def accept_a_draft(board: TaskBoard) -> None:
    board.accept(board.add_draft(ONE, "planner"))


def move_a_draft_first(board: TaskBoard) -> None:
    first, second = (board.add_draft(ONE, "planner") for _ in range(2))
    board.move_draft(second, first, "planner")


def remove_a_fixed_task(board: TaskBoard) -> None:
    board.add(ONE, fixes="1")
    board.remove("1")


OPERATIONS: dict[str, Operation] = {
    "add": lambda board: board.add(ONE),
    "add first": lambda board: board.add_first(ONE),
    "add a fix of the first": lambda board: board.add(ONE, fixes="1"),
    "append": lambda board: board.append(board.tasks[1]),
    "set a status": lambda board: board.set_status("2", "running", NOW),
    "set a prompt": lambda board: board.set_prompt("2", "two"),
    "set an attempt": lambda board: board.set_attempt("2", 1, 3),
    "add usage": lambda board: board.add_usage("2", Usage(turns=1)),
    "finish": lambda board: board.finish("3", "completed", NOW),
    "edit": lambda board: board.edit("2", TaskSpec(prompt="new")),
    "move records": lambda board: board.move_records({"one": "uno"}),
    "remove the first": lambda board: board.remove("1"),
    "remove the last": lambda board: board.remove("3"),
    "remove a fixed task": remove_a_fixed_task,
    "remove a draft": lambda board: board.remove_draft(board.add_draft(ONE, "pl"), "pl"),
    "accept a draft": accept_a_draft,
    "edit a draft": lambda board: board.edit_draft(board.add_draft(ONE, "pl"), ONE, "pl"),
    "move a draft first": move_a_draft_first,
    "restore": lambda board: board.restore((TaskState(id="2", task=ONE), board.get("3"))),
}


@pytest.mark.parametrize("operation", OPERATIONS.values(), ids=OPERATIONS.keys())
def test_the_changes_taken_turn_the_rows_before_into_the_board_after(operation: Operation) -> None:
    board = three_tasks()
    before = board.tasks
    operation(board)
    assert rows_applied(before, board.take_changes()) == board.tasks


@pytest.mark.parametrize("operation", OPERATIONS.values(), ids=OPERATIONS.keys())
def test_the_list_change_taken_turns_the_list_before_into_the_board_after(
    operation: Operation,
) -> None:
    board = three_tasks()
    board.take_list_change()
    before = board.tasks
    operation(board)
    assert apply_list_change(before, board.take_list_change()) == board.tasks


def test_a_list_change_carries_the_changed_tasks_in_run_order_and_the_removed_ids() -> None:
    board = three_tasks()
    board.take_list_change()
    board.set_attempt("3", 1, 3)
    board.add_first(ONE)
    board.remove("2")
    assert board.take_list_change() == TaskListChanged(
        changed=(board.get("4"), board.get("3")), removed=("2",), order=("4", "1", "3")
    )


def test_a_list_change_once_taken_is_not_taken_again() -> None:
    board = three_tasks()
    board.take_list_change()
    board.finish("2", "completed", NOW)
    board.take_list_change()
    assert board.take_list_change() == TaskListChanged(order=("1", "2", "3"))


def test_taking_the_list_change_leaves_the_rows_to_save_and_taking_those_leaves_it() -> None:
    board = three_tasks()
    board.take_list_change()
    board.finish("2", "completed", NOW)
    listed = board.take_list_change()
    board.set_attempt("3", 1, 3)
    rows = board.take_changes()
    assert listed.changed == (board.get("2"),)
    assert set(rows.written) == {"2", "3"}
    assert board.take_list_change().changed == (board.get("3"),)


def test_a_change_to_one_task_writes_that_tasks_row_alone() -> None:
    board = three_tasks()
    board.set_attempt("2", 1, 3)
    assert board.take_changes() == TaskRows(written={"2": TaskRow(1, board.get("2"))})


def test_changes_once_taken_are_not_taken_again() -> None:
    board = three_tasks()
    board.set_status("1", "running", NOW)
    board.take_changes()
    assert board.take_changes() == NO_ROWS


def test_a_task_taken_off_is_removed_and_those_after_it_move_up_unwritten() -> None:
    board = three_tasks()
    board.remove("2")
    assert board.take_changes() == TaskRows(moved={"3": 1}, removed=frozenset({"2"}))


def test_a_task_added_first_is_written_and_the_others_only_move() -> None:
    board = three_tasks()
    board.add_first(ONE)
    changes = board.take_changes()
    assert changes == TaskRows(
        written={"4": TaskRow(0, board.get("4"))}, moved={"1": 1, "2": 2, "3": 3}
    )


def test_a_task_changed_and_then_shifted_is_written_in_full_at_its_new_place() -> None:
    board = three_tasks()
    board.set_attempt("2", 1, 3)
    board.add_first(ONE)
    changes = board.take_changes()
    assert changes.written["2"] == TaskRow(2, board.get("2"))
    assert changes.moved == {"1": 1, "3": 3}


def test_a_task_shifted_and_then_changed_is_written_in_full_alone() -> None:
    board = three_tasks()
    board.add_first(ONE)
    board.set_attempt("2", 1, 3)
    changes = board.take_changes()
    assert changes.written["2"] == TaskRow(2, board.get("2")) and "2" not in changes.moved


def test_a_task_shifted_and_then_taken_off_is_removed_alone() -> None:
    board = three_tasks()
    board.add_first(ONE)
    board.remove("2")
    assert board.take_changes().moved == {"1": 1, "3": 2}


def test_a_task_added_after_it_was_taken_off_is_written_not_removed() -> None:
    board = three_tasks()
    state = board.get("2")
    board.remove("2")
    board.restore((*board.tasks, state))
    changes = board.take_changes()
    assert "2" in changes.written and not changes.removed


def test_a_restored_board_removes_the_tasks_it_no_longer_has() -> None:
    board = three_tasks()
    board.restore((TaskState(id="7", task=ONE),))
    changes = board.take_changes()
    assert changes.removed == {"1", "2", "3"} and set(changes.written) == {"7"}


Change = Callable[[TaskBoard, str], object]

ADDING: tuple[Change, ...] = (
    lambda board, _: board.add(ONE),
    lambda board, _: board.add_first(ONE),
)
"""Changes that add a task, which a board without tasks may have."""

CHANGING: tuple[Change, ...] = (
    lambda board, task_id: board.add(ONE, fixes=task_id),
    lambda board, task_id: board.add_usage(task_id, Usage(turns=1)),
    lambda board, task_id: board.remove(task_id),
)


def change_at_random(board: TaskBoard, choose: random.Random) -> None:
    """Make a change to ``board`` chosen by ``choose``: adding at either end or as a fix,
    changing a task, or removing one, the last three only once there are tasks."""
    ids = [state.id for state in board.tasks]
    change = choose.choice((*ADDING, *CHANGING) if ids else ADDING)
    change(board, choose.choice(ids) if ids else "")


@pytest.mark.parametrize("seed", range(20))
def test_changes_taken_now_and_then_keep_the_rows_in_step_through_random_changes(
    seed: int,
) -> None:
    choose = random.Random(seed)
    board = TaskBoard()
    saved: tuple[TaskState, ...] = ()
    for _ in range(60):
        change_at_random(board, choose)
        if choose.randrange(3) == 0:
            saved = rows_applied(saved, board.take_changes())
            assert saved == board.tasks


@pytest.mark.parametrize("seed", range(20))
def test_saving_and_publishing_each_keep_in_step_whichever_takes_the_changes_first(
    seed: int,
) -> None:
    choose = random.Random(seed)
    board = TaskBoard()
    saved: tuple[TaskState, ...] = ()
    published: tuple[TaskState, ...] = ()
    for _ in range(60):
        change_at_random(board, choose)
        if choose.randrange(3) == 0:
            saved = rows_applied(saved, board.take_changes())
            assert saved == board.tasks
        if choose.randrange(3) == 0:
            published = apply_list_change(published, board.take_list_change())
            assert published == board.tasks
    assert rows_applied(saved, board.take_changes()) == board.tasks
    assert apply_list_change(published, board.take_list_change()) == board.tasks


def test_changes_merged_are_the_changes_made_one_after_the_other() -> None:
    board = three_tasks()
    before = board.tasks
    board.set_status("1", "running", NOW)
    board.add(ONE)
    earlier = board.take_changes()
    board.remove("4")
    board.set_attempt("1", 1, 2)
    board.remove("2")
    merged = merge_rows(earlier, board.take_changes())
    assert rows_applied(before, merged) == board.tasks
    assert merged.removed == {"2", "4"}


def test_a_change_after_a_move_writes_the_row_in_full_at_its_new_place() -> None:
    board = three_tasks()
    board.add_first(ONE)
    earlier = board.take_changes()
    board.set_attempt("2", 1, 3)
    merged = merge_rows(earlier, board.take_changes())
    assert merged.written == {"4": TaskRow(0, board.get("4")), "2": TaskRow(2, board.get("2"))}
    assert merged.moved == {"1": 1, "3": 3}


def test_a_move_after_a_change_writes_the_changed_row_at_its_new_place() -> None:
    board = three_tasks()
    board.set_attempt("2", 1, 3)
    earlier = board.take_changes()
    board.add_first(ONE)
    merged = merge_rows(earlier, board.take_changes())
    assert merged.written == {"2": TaskRow(2, board.get("2")), "4": TaskRow(0, board.get("4"))}
    assert merged.moved == {"1": 1, "3": 3}


def test_a_removal_after_a_move_drops_the_move() -> None:
    board = three_tasks()
    board.add_first(ONE)
    earlier = board.take_changes()
    board.remove("2")
    merged = merge_rows(earlier, board.take_changes())
    assert merged.moved == {"1": 1, "3": 2} and merged.removed == {"2"}


def test_moves_merged_keep_the_latest_place() -> None:
    board = three_tasks()
    board.add_first(ONE)
    earlier = board.take_changes()
    board.add_first(ONE)
    merged = merge_rows(earlier, board.take_changes())
    assert merged.moved == {"1": 2, "2": 3, "3": 4}
    assert merged.written == {"5": TaskRow(0, board.get("5")), "4": TaskRow(1, board.get("4"))}


@pytest.mark.parametrize("seed", range(20))
def test_changes_merged_now_and_then_keep_the_rows_in_step_through_random_changes(
    seed: int,
) -> None:
    choose = random.Random(seed)
    board = TaskBoard()
    saved: tuple[TaskState, ...] = ()
    unsaved = NO_ROWS
    for _ in range(60):
        change_at_random(board, choose)
        unsaved = merge_rows(unsaved, board.take_changes())
        if choose.randrange(4) == 0:
            saved, unsaved = rows_applied(saved, unsaved), NO_ROWS
            assert saved == board.tasks


def test_a_row_written_after_it_was_removed_is_written_alone() -> None:
    row = TaskRow(0, TaskState(id="1", task=ONE))
    merged = merge_rows(TaskRows(removed=frozenset({"1"})), TaskRows(written={"1": row}))
    assert merged == TaskRows(written={"1": row})


def test_no_rows_are_no_change_and_any_row_is_one() -> None:
    row = TaskRow(0, TaskState(id="1", task=ONE))
    assert not NO_ROWS
    assert TaskRows(written={"1": row}) and TaskRows(removed=frozenset({"1"}))
    assert TaskRows(moved={"1": 0})
