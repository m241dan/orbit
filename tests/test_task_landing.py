"""When a task has settled: the unfinished statuses, where a completed task's work stands as it
merges, waits for a merge hold or is written in place, and what says it ended undone."""

import pytest

from orbit.headless.task_landing import (
    Holding,
    InPlace,
    Landing,
    Merged,
    Subject,
    Unlanded,
    Unsettled,
    Waiting,
    settle_landing,
    word_ending,
)
from orbit.protocol import UNSETTLED_STATUSES, TaskMerged, TaskSpec, TaskState, TaskStatus

MERGED = TaskMerged(task_id="t", result="merged", commit="abc123")
CONFLICT = TaskMerged(task_id="t", result="conflict", detail="Rebase hit a conflict.")


def test_unfinished_statuses_are_pending_and_active_but_not_drafts() -> None:
    assert frozenset({"pending", "running", "verifying"}) == UNSETTLED_STATUSES


@pytest.mark.parametrize(
    ("merge", "waiting", "held", "landing"),
    [
        (MERGED, "not_waiting", "unheld", Merged("abc123")),
        (MERGED, "waiting", "held", Merged("abc123")),
        (CONFLICT, "not_waiting", "unheld", Unlanded(CONFLICT)),
        (None, "waiting", "unheld", Unsettled()),
        (None, "waiting", "held", Unsettled()),
        (None, "not_waiting", "held", Unlanded()),
        (None, "not_waiting", "unheld", InPlace()),
    ],
)
def test_a_completed_tasks_work_settles_as_its_merge_and_hold_say(
    merge: TaskMerged | None, waiting: Waiting, held: Holding, landing: Landing
) -> None:
    assert settle_landing(merge, waiting, held) == landing


SUBJECT = Subject("The task", {"unverified": "The work"})


@pytest.mark.parametrize(
    ("status", "reason", "words"),
    [
        ("gave_up", "", "The task gave up."),
        ("gave_up", "too hard", "The task gave up: too hard"),
        ("unverified", "", "The work didn't pass verification."),
        ("unverified", "tests fail", "The work didn't pass verification: tests fail"),
        ("error", "", "The task failed."),
        ("error", "crashed", "The task failed: crashed"),
        ("cancelled", "", "The task was stopped."),
        ("cancelled", "by the user", "The task was stopped: by the user"),
        ("completed", "", "The task ended."),
        ("completed", "oddly", "The task ended: oddly"),
    ],
)
def test_an_ending_is_worded_by_status_of_its_subject_with_its_reason(
    status: TaskStatus, reason: str, words: str
) -> None:
    task = TaskState(id="t", task=TaskSpec(prompt="Do it"), status=status, reason=reason)
    assert word_ending(task, SUBJECT) == words
