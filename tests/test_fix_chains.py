from datetime import UTC, datetime

import pytest

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.fix_chains import (
    find_root_id_even_removed,
    find_root_on_board,
    list_fixed_chain,
)
from orbit.protocol import TaskSpec, TaskState

NOW = datetime(2026, 12, 30, tzinfo=UTC)


def chain(*links: tuple[str, str | None]) -> dict[str, TaskState]:
    return {
        task_id: TaskState(id=task_id, task=TaskSpec(prompt="Fix it."), fixes=fixes)
        for task_id, fixes in links
    }


@pytest.mark.parametrize(
    ("tasks", "fixed"),
    [
        (chain(("7", None)), ("7",)),
        (chain(("7", "6"), ("6", "5"), ("5", None)), ("7", "6", "5")),
        (chain(("7", "6"), ("6", "5")), ("7", "6")),
        (chain(("7", "6"), ("6", "7")), ("7", "6")),
        (chain(("7", "7")), ("7",)),
        (chain(), ()),
    ],
    ids=["no fixes", "a chain of three", "a missing link", "a cycle", "fixing itself", "missing"],
)
def test_a_chain_of_fixes_runs_from_the_task_up_to_its_root_once_each(
    tasks: dict[str, TaskState], fixed: tuple[str, ...]
) -> None:
    assert list_fixed_chain("7", tasks.get) == fixed


def cyclic_board() -> TaskBoard:
    board = TaskBoard()
    board.restore(tuple(chain(("1", "3"), ("2", "1"), ("3", "2")).values()), 3)
    return board


def test_a_board_lists_a_cycle_of_fixes_once_each() -> None:
    board = cyclic_board()
    assert board.list_fixed(board.get("3")) == ("3", "2", "1")


def test_a_board_lists_the_fixes_of_a_task_in_a_cycle_in_run_order() -> None:
    assert [state.id for state in cyclic_board().list_fixes("2")] == ["1", "2", "3"]


def test_a_fix_completing_in_a_cycle_completes_the_others_once_each() -> None:
    board = cyclic_board()
    board.finish("2", "unverified", NOW)
    board.note_merge("3", "merged", "abc")
    board.finish("3", "completed", NOW)
    assert (board.get("2").status, board.get("2").landed_fix) == ("completed", "3")


def test_the_root_of_a_cycle_of_fixes_is_the_last_task_before_it_repeats() -> None:
    tasks = chain(("1", "3"), ("2", "1"), ("3", "2"))
    assert find_root_on_board(tasks["3"], tasks.get).id == "1"


@pytest.mark.parametrize(
    ("tasks", "root"),
    [
        (chain(("7", None)), "7"),
        (chain(("7", "6"), ("6", "5"), ("5", None)), "5"),
        (chain(("7", "6"), ("6", "5")), "5"),
        (chain(("7", "6"), ("6", "7")), "6"),
        (chain(("7", "7")), "7"),
        (chain(), "7"),
    ],
    ids=["no fixes", "a chain of three", "a removed root", "a cycle", "fixing itself", "removed"],
)
def test_the_root_id_of_a_chain_of_fixes_is_its_last_task_or_the_first_removed_one(
    tasks: dict[str, TaskState], root: str
) -> None:
    assert find_root_id_even_removed("7", tasks.get) == root


def test_the_root_id_and_the_fix_root_agree_while_every_link_is_on_the_board() -> None:
    tasks = chain(("7", "6"), ("6", "5"), ("5", None))
    assert find_root_id_even_removed("7", tasks.get) == find_root_on_board(tasks["7"], tasks.get).id


def test_the_root_id_keeps_a_removed_root_the_fix_root_stops_before() -> None:
    tasks = chain(("7", "6"), ("6", "5"))
    assert (
        find_root_id_even_removed("7", tasks.get),
        find_root_on_board(tasks["7"], tasks.get).id,
    ) == ("5", "6")


@pytest.mark.parametrize(
    ("tasks", "root"),
    [
        (chain(("7", None)), "7"),
        (chain(("7", "6"), ("6", "5"), ("5", None)), "5"),
        (chain(("7", "6"), ("6", "5")), "6"),
        (chain(("6", "5")), "6"),
        (chain(("7", "7")), "7"),
    ],
    ids=["no fixes", "a chain of three", "a removed root", "removed itself", "fixing itself"],
)
def test_the_root_on_the_board_is_the_deepest_task_found_or_the_task_itself(
    tasks: dict[str, TaskState], root: str
) -> None:
    start = tasks.get("7", TaskState(id="7", task=TaskSpec(prompt="Fix it."), fixes="6"))
    assert find_root_on_board(start, tasks.get).id == root


def test_a_task_fixing_a_task_no_longer_on_the_board_is_its_own_root() -> None:
    start = TaskState(id="7", task=TaskSpec(prompt="Fix it."), fixes="6")
    assert find_root_on_board(start, chain().get) == start
