import pytest

from orbit.agent.domain.endings import error
from orbit.agent.domain.unchecked_work import (
    UNCHECKED_WAIT,
    choose_unchecked_end,
    drop_unchecked,
    is_fix_left_unlanded,
    is_left_unchecked,
    is_to_run_again,
    keep_unchecked,
    word_unchecked_again,
    word_unchecked_reply,
    word_unchecked_rerun_prompt,
    word_unchecked_wait,
)
from orbit.protocol import TaskSpec, TaskState, TaskStatus

NO_COMMIT = "The mirror /m.git has no commit c1."


@pytest.mark.parametrize(
    ("unchecked", "task_id", "kept"),
    [
        ((), "1", ("1",)),
        (("1",), "2", ("1", "2")),
        (("1", "2"), "1", ("1", "2")),
    ],
)
def test_keeping_a_tasks_work_unchecked_adds_it_once_oldest_first(
    unchecked: tuple[str, ...], task_id: str, kept: tuple[str, ...]
) -> None:
    assert keep_unchecked(unchecked, task_id) == kept


@pytest.mark.parametrize(
    ("unchecked", "task_id", "left"),
    [
        (("1", "2"), "1", ("2",)),
        (("1",), "2", ("1",)),
        ((), "1", ()),
    ],
)
def test_dropping_a_task_leaves_the_others_kept_in_order(
    unchecked: tuple[str, ...], task_id: str, left: tuple[str, ...]
) -> None:
    assert drop_unchecked(unchecked, task_id) == left


@pytest.mark.parametrize(
    ("unchecked", "task_id", "end"),
    [
        ((), "1", "kept"),
        (("2",), "1", "kept"),
        (("1",), "1", "failed"),
        (("2", "1"), "1", "failed"),
    ],
)
def test_work_orbit_couldnt_check_is_kept_once_and_fails_when_its_rerun_cant_be_checked_either(
    unchecked: tuple[str, ...], task_id: str, end: str
) -> None:
    assert choose_unchecked_end(unchecked, task_id) == end


def test_the_task_whose_rerun_couldnt_be_checked_ends_in_error_naming_the_failure() -> None:
    assert word_unchecked_again(NO_COMMIT) == (
        f"Error: Orbit couldn't make a checkout of its own to check the work again: {NO_COMMIT}",
        f"Orbit couldn't make a checkout of its own to check the work again: {NO_COMMIT}\n\n"
        "The work is put aside as unverified orbit work when the next task starts; see git"
        " stash list. Edit the task to run it again.",
    )


def ended(status: TaskStatus, reason: str) -> TaskState:
    return TaskState(id="1", task=TaskSpec(prompt="Fix parsing."), status=status, reason=reason)


@pytest.mark.parametrize(
    ("state", "left"),
    [
        (ended("error", word_unchecked_again(NO_COMMIT)[0]), True),
        (ended("cancelled", word_unchecked_again(NO_COMMIT)[0]), False),
        (ended("pending", UNCHECKED_WAIT), False),
        (ended("error", error(NO_COMMIT)[0]), False),
        (
            ended("error", error("Orbit couldn't make a checkout of its own to check the work")[0]),
            False,
        ),
    ],
)
def test_only_a_task_whose_rerun_couldnt_be_checked_either_is_left_unchecked(
    state: TaskState, left: bool
) -> None:
    assert is_left_unchecked(state) is left


@pytest.mark.parametrize(
    ("status", "reason", "unlanded"),
    [
        ("unverified", "Failed: 1 test failed", True),
        ("error", word_unchecked_again(NO_COMMIT)[0], True),
        ("error", error(NO_COMMIT)[0], False),
        ("cancelled", word_unchecked_again(NO_COMMIT)[0], False),
    ],
)
def test_a_fix_is_left_unlanded_unless_cut_short_to_run_again(
    status: TaskStatus, reason: str, unlanded: bool
) -> None:
    assert is_fix_left_unlanded(status, reason) is unlanded


@pytest.mark.parametrize(
    ("state", "again"),
    [
        (ended("pending", UNCHECKED_WAIT), True),
        (ended("error", error(NO_COMMIT)[0]), True),
        (ended("cancelled", word_unchecked_again(NO_COMMIT)[0]), True),
        (ended("error", word_unchecked_again(NO_COMMIT)[0]), False),
        (ended("completed", ""), False),
    ],
)
def test_a_task_left_unchecked_is_not_still_to_run(state: TaskState, again: bool) -> None:
    assert is_to_run_again(state) is again


def test_the_reply_names_orbits_failure_and_tells_the_agent_its_work_is_kept() -> None:
    assert word_unchecked_reply(NO_COMMIT) == (
        f"Orbit couldn't make a checkout of its own to check your work: {NO_COMMIT}\n\n"
        "That's Orbit's failure, not your work's. Your work is kept, and a new agent checks it"
        " again. End your turn now."
    )


def test_the_task_waits_with_the_failure_in_its_detail() -> None:
    assert word_unchecked_wait(NO_COMMIT) == (
        UNCHECKED_WAIT,
        f"Orbit couldn't make a checkout of its own: {NO_COMMIT}",
    )


def test_the_rerun_prompt_says_the_work_is_kept_before_the_tasks_own() -> None:
    assert word_unchecked_rerun_prompt("Fix parsing.") == (
        "Your earlier attempt's work is kept in the checkout: Orbit couldn't make a checkout of its"
        " own to check it. Confirm the work is ready, then claim it again with complete_task."
        "\n\nFix parsing."
    )
