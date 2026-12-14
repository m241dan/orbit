"""The task list as the list_tasks and read_task tools give it: pages of lines, and one task."""

import pytest

from orbit.agent.domain.board import (
    NO_PAGE,
    read_page_number,
    word_task,
    word_task_line,
    word_task_list_page,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.protocol import PLANNER_ORIGIN, REVIEWER, TaskSpec, TaskState, TaskStatus


def task(
    task_id: int, status: TaskStatus = "pending", reason: str = "", reason_detail: str = ""
) -> TaskState:
    """Task ``task_id``, titled ``Task <id>``, in ``status``, ended for ``reason``, in full
    ``reason_detail``."""
    return TaskState(
        id=str(task_id),
        task=TaskSpec(prompt=f"Task {task_id}\n\nDo it."),
        status=status,
        reason=reason,
        reason_detail=reason_detail,
    )


def finished(first: int, count: int) -> list[TaskState]:
    """``count`` finished tasks from id ``first`` on, every third unverified."""
    return [
        task(task_id, "unverified" if task_id % 3 == 0 else "completed")
        for task_id in range(first, first + count)
    ]


def ids(page: str) -> list[str]:
    """The ids of the tasks ``page`` lists, in its order."""
    return [line.split(" · ")[0] for line in page.splitlines() if " · " in line]


def test_a_task_line_names_its_id_title_status_role_and_origin() -> None:
    state = TaskState(
        id="7",
        task=TaskSpec(prompt="Add a flag\n\nAdd --fast.", role=REVIEWER),
        origin=PLANNER_ORIGIN,
    )
    assert word_task_line(state) == "7 · Add a flag · pending · reviewer · planner"


def test_a_task_line_ends_with_its_reason_and_its_detail() -> None:
    reason = task(3, "gave_up", reason="Gave up: no tests", reason_detail="No tests to run.")
    bare = task(4, "cancelled", reason="Stopped by you")
    assert word_task_line(reason) == (
        "3 · Task 3 · gave_up · coder · manual · Gave up: no tests: No tests to run."
    )
    assert word_task_line(bare) == "4 · Task 4 · cancelled · coder · manual · Stopped by you"


def test_a_tasks_text_is_its_line_then_its_full_prompt() -> None:
    state = task(2, "running")
    assert word_task(state) == "2 · Task 2 · running · coder · manual\n\nTask 2\n\nDo it."


def test_an_empty_board_has_no_tasks_yet() -> None:
    assert word_task_list_page((), 1) == "No tasks yet."
    assert word_task_list_page((), 2) == "No tasks yet."


def test_with_none_finished_page_one_lists_every_task_in_run_order_without_a_footer() -> None:
    page = word_task_list_page((task(1), task(2, "draft"), task(3, "running")), 1)
    assert page == "\n".join(
        (
            "1 · Task 1 · pending · coder · manual",
            "2 · Task 2 · draft · coder · manual",
            "3 · Task 3 · running · coder · manual",
        )
    )


def board_of_47() -> list[TaskState]:
    """45 finished tasks, ids 1 to 45 in run order, with two unfinished among them."""
    return [*finished(1, 20), task(100), *finished(21, 25), task(101, "draft")]


def test_page_one_lists_the_unfinished_then_the_twenty_newest_finished() -> None:
    page = word_task_list_page(board_of_47(), 1)
    assert ids(page) == ["100", "101", *(str(n) for n in range(45, 25, -1))]
    assert page.endswith("\n\nFinished tasks: page 1 of 3; list_tasks(page=2) shows the next 20.")


def test_a_later_page_lists_only_its_slice_of_finished_tasks_newest_first() -> None:
    page = word_task_list_page(board_of_47(), 2)
    assert ids(page) == [str(n) for n in range(25, 5, -1)]
    assert page.endswith("\n\nFinished tasks: page 2 of 3; list_tasks(page=3) shows the next 20.")


def test_the_last_page_lists_the_oldest_finished_without_a_next_clause() -> None:
    page = word_task_list_page(board_of_47(), 3)
    assert ids(page) == ["5", "4", "3", "2", "1"]
    assert page.endswith("\n\nFinished tasks: page 3 of 3.")


def test_unverified_tasks_count_as_finished() -> None:
    page = word_task_list_page(finished(1, 3), 1)
    assert ids(page) == ["3", "2", "1"]
    assert "3 · Task 3 · unverified" in page
    assert page.endswith("\n\nFinished tasks: page 1 of 1.")


@pytest.mark.parametrize(
    ("finished_count", "page", "reply"),
    [
        (45, 4, "There are only 3 pages of finished tasks."),
        (20, 2, "There is only 1 page of finished tasks."),
        (0, 2, "There are no finished tasks yet."),
    ],
)
def test_a_page_beyond_the_last_says_how_many_there_are(
    finished_count: int, page: int, reply: str
) -> None:
    assert word_task_list_page([task(100), *finished(1, finished_count)], page) == reply


@pytest.mark.parametrize("status", ["error", "gave_up", "cancelled"])
def test_a_task_that_ended_badly_is_unfinished_and_on_page_one(status: TaskStatus) -> None:
    board = [*finished(1, 25), task(100, status, reason="It broke")]
    page = word_task_list_page(board, 1)
    assert page.startswith(f"100 · Task 100 · {status} · coder · manual · It broke\n")
    assert "100" not in ids(word_task_list_page(board, 2))


@pytest.mark.parametrize(("value", "number"), [(None, 1), (1, 1), (3, 3)])
def test_a_page_number_is_a_whole_number_one_or_more_and_one_unless_given(
    value: int | None, number: int
) -> None:
    arguments = {} if value is None else {"page": value}
    assert read_page_number(arguments) == number


@pytest.mark.parametrize("value", [0, -2, "two", "2", 1.5, True, None])
def test_anything_else_is_refused_as_no_page_number(value: object) -> None:
    assert read_page_number({"page": value}) == ArgumentsRefused(NO_PAGE)
    assert NO_PAGE == "page must be a whole number, 1 or more."
