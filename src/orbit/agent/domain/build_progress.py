from dataclasses import dataclass
from datetime import datetime, timedelta

from orbit.protocol import HabitatProgress

PROGRESS_INTERVAL = timedelta(milliseconds=500)


@dataclass(frozen=True)
class ProgressThrottle:
    sent_at: datetime | None = None
    held: HabitatProgress | None = None


@dataclass(frozen=True)
class Throttled:
    throttle: ProgressThrottle
    sent: HabitatProgress | None


def pass_line(throttle: ProgressThrottle, line: HabitatProgress, now: datetime) -> Throttled:
    if throttle.sent_at is None or now - throttle.sent_at >= PROGRESS_INTERVAL:
        return Throttled(ProgressThrottle(now), line)
    return Throttled(ProgressThrottle(throttle.sent_at, line), None)


def end_phase(throttle: ProgressThrottle) -> Throttled:
    return Throttled(ProgressThrottle(throttle.sent_at), throttle.held)


def find_flush_time(throttle: ProgressThrottle) -> datetime | None:
    if throttle.held is None or throttle.sent_at is None:
        return None
    return throttle.sent_at + PROGRESS_INTERVAL


def flush_held(throttle: ProgressThrottle, now: datetime) -> Throttled:
    due = find_flush_time(throttle)
    if throttle.held is None or due is None or now < due:
        return Throttled(throttle, None)
    return Throttled(ProgressThrottle(now), throttle.held)
