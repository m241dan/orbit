"""When a task and its verification started and ended, as its status changes."""

from datetime import datetime

from orbit.protocol import TaskState, TaskStatus

TimeUpdate = dict[str, datetime | None]
"""Changes to a task's time fields, by field name; none clears a field."""

# Statuses of a fix that stopped short, whose work is still in the tree: it runs before any other
# task puts that work aside.
CUT_SHORT: frozenset[TaskStatus] = frozenset({"error", "cancelled"})
# Statuses of a task whose run has ended, however it ended: not one still to run, nor a draft.
FINAL: frozenset[TaskStatus] = CUT_SHORT | {"completed", "unverified", "gave_up"}

# What a task run afresh loses: when it last ended, and its last verification.
_AFRESH: TimeUpdate = {"ended_at": None, "verify_started_at": None, "verify_ended_at": None}


def retime(state: TaskState, status: TaskStatus, now: datetime) -> TimeUpdate:
    """The changes to ``state``'s times as it moves to ``status`` at ``now``.

    Running starts the task's clock afresh, but for a fix after a failed verification, which
    goes on with the same run; verifying starts its verification's. Leaving verifying ends the
    verification, and an ending ends the task, keeping when it started. Pending after an
    ending, a retry queued, forgets when the task ended; drafts and pending change no other
    times."""
    left = _leave_verifying(state, status, now)
    match status:
        case "running":
            return _start(state, now)
        case "verifying":
            return {"verify_started_at": now, "verify_ended_at": None}
        case "draft" | "pending":
            return left | requeue_times(state)
        case _:
            return left | {"ended_at": now}


def _start(state: TaskState, now: datetime) -> TimeUpdate:
    """The changes to ``state``'s times as it starts running at ``now``: afresh, but for a fix
    after a failed verification, which only ends that verification."""
    if state.status == "verifying":
        return {"verify_ended_at": now}
    return {"started_at": now} | _AFRESH


def requeue_times(state: TaskState) -> TimeUpdate:
    """The changes to ``state``'s times as it's queued to run again: when it ended is
    forgotten, if it had ended."""
    return {"ended_at": None} if state.status in FINAL else {}


def _leave_verifying(state: TaskState, status: TaskStatus, now: datetime) -> TimeUpdate:
    """When ``state``'s verification ended, ``now``, if it moves from verifying to
    ``status``, another status."""
    return {"verify_ended_at": now} if state.status == "verifying" and status != "verifying" else {}
