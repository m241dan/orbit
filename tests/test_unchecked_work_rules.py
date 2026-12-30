import pytest

from orbit.agent.domain.unchecked_work import (
    UNCHECKED_WAIT,
    drop_unchecked,
    keep_unchecked,
    word_unchecked_reply,
    word_unchecked_rerun_prompt,
    word_unchecked_wait,
)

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
