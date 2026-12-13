"""How a habitat's build sends its progress: at most one line each
:data:`PROGRESS_INTERVAL`, the latest line held back meanwhile, and a phase's last line always
sent as it ends; a line held back is sent once the interval ends, unless a newer line or the
phase's end beats it."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from orbit.protocol import HabitatProgress

PROGRESS_INTERVAL = timedelta(milliseconds=500)
"""How long after sending a line of a habitat's progress the next may be sent."""


@dataclass(frozen=True)
class ProgressThrottle:
    """When a line of progress was last sent, ``sent_at``, if one was, and the latest line
    since, ``held``, not sent."""

    sent_at: datetime | None = None
    held: HabitatProgress | None = None


@dataclass(frozen=True)
class Throttled:
    """The ``throttle`` after a line came or a phase ended, and the line to send then,
    ``sent``, if any."""

    throttle: ProgressThrottle
    sent: HabitatProgress | None


def pass_line(throttle: ProgressThrottle, line: HabitatProgress, now: datetime) -> Throttled:
    """``line``, come ``now``, sent if no line was sent within :data:`PROGRESS_INTERVAL`, else
    held back in its predecessor's place."""
    if throttle.sent_at is None or now - throttle.sent_at >= PROGRESS_INTERVAL:
        return Throttled(ProgressThrottle(now), line)
    return Throttled(ProgressThrottle(throttle.sent_at, line), None)


def end_phase(throttle: ProgressThrottle) -> Throttled:
    """The line held back, sent as its phase ends, its last; none if the last was sent."""
    return Throttled(ProgressThrottle(throttle.sent_at), throttle.held)


def find_flush_time(throttle: ProgressThrottle) -> datetime | None:
    """When the line held back is due, :data:`PROGRESS_INTERVAL` after the last was sent; none
    without one held."""
    if throttle.held is None or throttle.sent_at is None:
        return None
    return throttle.sent_at + PROGRESS_INTERVAL


def flush_held(throttle: ProgressThrottle, now: datetime) -> Throttled:
    """The line held back, sent ``now`` if it's due by then; nothing sent otherwise."""
    due = find_flush_time(throttle)
    if throttle.held is None or due is None or now < due:
        return Throttled(throttle, None)
    return Throttled(ProgressThrottle(now), throttle.held)
