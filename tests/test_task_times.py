"""When a task and its verification started and ended, as its status changes."""

from datetime import UTC, datetime

import pytest

from orbit.agent.domain.task_times import TimeUpdate, requeue_times, retime
from orbit.protocol import TaskSpec, TaskState, TaskStatus

T0, T1, T2, T3, T4, T5, T6 = (datetime(2026, 12, 1, hour, tzinfo=UTC) for hour in range(7))


def task(status: TaskStatus, **times: datetime) -> TaskState:
    """A task at ``status`` with ``times``."""
    return TaskState(id="1", task=TaskSpec(prompt="one"), status=status).model_copy(update=times)


VERIFIED = {"started_at": T1, "verify_started_at": T2}
ENDED = {**VERIFIED, "verify_ended_at": T3, "ended_at": T3}
AFRESH: TimeUpdate = {"ended_at": None, "verify_started_at": None, "verify_ended_at": None}

CASES: list[tuple[str, TaskState, TaskStatus, datetime, TimeUpdate]] = [
    ("pending to running starts it", task("pending"), "running", T1, {"started_at": T1, **AFRESH}),
    (
        "running to verifying starts its verification",
        task("running", started_at=T1),
        "verifying",
        T2,
        {"verify_started_at": T2, "verify_ended_at": None},
    ),
    (
        "verifying to completed ends both, keeping the start",
        task("verifying", **VERIFIED),
        "completed",
        T3,
        {"verify_ended_at": T3, "ended_at": T3},
    ),
    (
        "a retry of a completed task starts it afresh",
        task("completed", **ENDED),
        "running",
        T4,
        {"started_at": T4, **AFRESH},
    ),
    ("a pending task cancelled only ends", task("pending"), "cancelled", T5, {"ended_at": T5}),
    (
        "a running task in error ends without verification times",
        task("running", started_at=T1),
        "error",
        T6,
        {"ended_at": T6},
    ),
    (
        "a fix after a failed verification goes on with its run",
        task("verifying", **VERIFIED),
        "running",
        T3,
        {"verify_ended_at": T3},
    ),
    (
        "verifying left for pending ends the verification",
        task("verifying", **VERIFIED),
        "pending",
        T3,
        {"verify_ended_at": T3},
    ),
    (
        "pending after an ending forgets when it ended",
        task("unverified", **ENDED),
        "pending",
        T4,
        {"ended_at": None},
    ),
    ("a draft accepted changes no times", task("draft"), "pending", T1, {}),
    ("a pending task made a draft changes no times", task("pending"), "draft", T1, {}),
]


@pytest.mark.parametrize(
    ("state", "status", "now", "expected"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_a_status_change_retimes_the_task_as_the_rule_says(
    state: TaskState, status: TaskStatus, now: datetime, expected: TimeUpdate
) -> None:
    assert retime(state, status, now) == expected


def test_a_task_queued_again_after_ending_forgets_when_it_ended() -> None:
    assert requeue_times(task("gave_up", **ENDED)) == {"ended_at": None}


def test_a_task_queued_again_before_ending_keeps_its_times() -> None:
    assert requeue_times(task("pending")) == {}


def test_a_task_saved_before_times_were_kept_has_none() -> None:
    state = TaskState.model_validate({"id": "1", "task": {"prompt": "one"}, "status": "completed"})
    assert (state.started_at, state.ended_at, state.verify_started_at, state.verify_ended_at) == (
        None,
        None,
        None,
        None,
    )
