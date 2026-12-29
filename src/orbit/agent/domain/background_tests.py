from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from orbit.protocol import ACTIVE_STATUSES, MANUAL_ORIGIN, PLANNER_ORIGIN, TaskState

IN_USE_WINDOW = timedelta(hours=1)

COUNTED_ORIGINS = frozenset({MANUAL_ORIGIN, PLANNER_ORIGIN})


@dataclass(frozen=True)
class Working:
    pass


@dataclass(frozen=True)
class RecentlyUsed:
    until: datetime


@dataclass(frozen=True)
class NotInUse:
    pass


UseState = Working | RecentlyUsed | NotInUse


def find_use_state(
    now: datetime,
    opened_at: datetime,
    last_message_at: datetime | None,
    tasks: Iterable[TaskState],
) -> UseState:
    """Whether the workspace opened at ``opened_at`` is in use at ``now``, from the person's last
    message to it and its tasks; only those of :data:`COUNTED_ORIGINS` count, and only once
    they ended at or after it opened."""
    counted = tuple(task for task in tasks if task.origin in COUNTED_ORIGINS)
    if any(task.status in ACTIVE_STATUSES for task in counted):
        return Working()
    return find_recent_use(now, find_last_use(opened_at, last_message_at, counted))


def find_recent_use(now: datetime, last_use: datetime | None) -> RecentlyUsed | NotInUse:
    if last_use is None or now >= last_use + IN_USE_WINDOW:
        return NotInUse()
    return RecentlyUsed(until=last_use + IN_USE_WINDOW)


def find_last_use(
    opened_at: datetime, last_message_at: datetime | None, counted: Iterable[TaskState]
) -> datetime | None:
    ends = (task.ended_at for task in counted if task.ended_at is not None)
    messages = () if last_message_at is None else (last_message_at,)
    return max((*(end for end in ends if end >= opened_at), *messages), default=None)
