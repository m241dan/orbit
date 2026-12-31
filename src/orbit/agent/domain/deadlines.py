from dataclasses import dataclass
from datetime import timedelta

type MonotonicInstant = timedelta
"""An instant on a monotonic clock, as the time since its fixed but arbitrary origin."""


@dataclass(frozen=True)
class NoDeadline:
    pass


@dataclass(frozen=True)
class DeadlinePaused:
    left: timedelta


@dataclass(frozen=True)
class DeadlineRunning:
    ends: MonotonicInstant


type Deadline = NoDeadline | DeadlinePaused | DeadlineRunning
"""A time limit counted only while it runs: none at all, paused with the time ``left``, or
running until it ``ends``."""

NO_DEADLINE = NoDeadline()


def start_deadline(minutes: float | None) -> Deadline:
    return NO_DEADLINE if minutes is None else DeadlinePaused(timedelta(minutes=minutes))


def resume_deadline(deadline: Deadline, now: MonotonicInstant) -> Deadline:
    match deadline:
        case DeadlinePaused(left):
            return DeadlineRunning(now + left)
        case _:
            return deadline


def pause_deadline(deadline: Deadline, now: MonotonicInstant) -> Deadline:
    match deadline:
        case DeadlineRunning(ends):
            return DeadlinePaused(max(ends - now, timedelta()))
        case _:
            return deadline


def find_running_time_left(deadline: Deadline, now: MonotonicInstant) -> timedelta | None:
    """The time ``deadline`` has left as of ``now`` while it runs, never below nothing; none while
    it's paused or there's no deadline."""
    match deadline:
        case DeadlineRunning(ends):
            return max(ends - now, timedelta())
        case _:
            return None
