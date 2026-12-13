"""How a habitat's build sends its progress: at most one line each
:data:`PROGRESS_INTERVAL`, the latest line held back meanwhile, and a phase's last line always
sent as it ends."""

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
