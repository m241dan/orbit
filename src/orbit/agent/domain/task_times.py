from datetime import datetime

from orbit.protocol import FINAL_STATUSES, TaskState, TaskStatus

TimeUpdate = dict[str, datetime | None]

_CLEARED_ON_RUN_AFRESH: TimeUpdate = {
    "ended_at": None,
    "verify_started_at": None,
    "verify_ended_at": None,
}


def retime(state: TaskState, status: TaskStatus, now: datetime) -> TimeUpdate:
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
    if state.status == "verifying":
        return {"verify_ended_at": now}
    return {"started_at": now} | _CLEARED_ON_RUN_AFRESH


def requeue_times(state: TaskState) -> TimeUpdate:
    return {"ended_at": None} if state.status in FINAL_STATUSES else {}


def _leave_verifying(state: TaskState, status: TaskStatus, now: datetime) -> TimeUpdate:
    return {"verify_ended_at": now} if state.status == "verifying" and status != "verifying" else {}
