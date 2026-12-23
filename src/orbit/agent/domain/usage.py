import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from orbit.protocol import UsageChanged, UsageLimit

REFRESH_INTERVAL = timedelta(seconds=300)
MIN_REFRESH_INTERVAL = timedelta(seconds=60)
MAX_RETRY_WAIT = timedelta(seconds=3600)

_SHOWN_WINDOWS = (("five_hour", "Session"), ("seven_day", "Week"))


@dataclass(frozen=True)
class UsageReport:
    limits: tuple[UsageLimit, ...]


@dataclass(frozen=True)
class UsageRateLimited:
    retry_after: timedelta | None


@dataclass(frozen=True)
class UsageUnavailable:
    reason: str


UsageFetch = UsageReport | UsageRateLimited | UsageUnavailable


def parse_usage(payload: object) -> tuple[UsageLimit, ...]:
    """Raises :class:`ValueError` when ``payload`` is malformed."""
    if not isinstance(payload, dict):
        raise ValueError(f"usage isn't an object: {payload!r}")
    limits = (_parse_window(payload.get(key), label) for key, label in _SHOWN_WINDOWS)
    return tuple(limit for limit in limits if limit is not None)


def _parse_window(window: object, label: str) -> UsageLimit | None:
    if window is None:
        return None
    if not isinstance(window, dict):
        raise ValueError(f"{label} usage isn't an object: {window!r}")
    utilization = window.get("utilization")
    if utilization is None:
        return None
    percent = _parse_percent(utilization, label)
    return UsageLimit(label=label, percent=percent, resets_at=_parse_time(window.get("resets_at")))


def _parse_percent(utilization: object, label: str) -> float:
    if isinstance(utilization, bool) or not isinstance(utilization, int | float):
        raise ValueError(f"{label} utilization isn't a number: {utilization!r}")
    if isinstance(utilization, float) and not math.isfinite(utilization):
        raise ValueError(f"{label} utilization isn't finite: {utilization!r}")
    return float(min(max(utilization, 0), 100))


def _parse_time(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"reset time isn't a string: {value!r}")
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def next_delay(outcome: UsageFetch) -> timedelta:
    match outcome:
        case UsageRateLimited(retry_after) if retry_after is not None and retry_after > timedelta():
            return min(max(retry_after, MIN_REFRESH_INTERVAL), MAX_RETRY_WAIT)
        case _:
            return REFRESH_INTERVAL


def refresh_due(since_last_fetch: timedelta, last_outcome: UsageFetch) -> bool:
    if isinstance(last_outcome, UsageRateLimited):
        return since_last_fetch >= next_delay(last_outcome)
    return since_last_fetch >= MIN_REFRESH_INTERVAL


def usage_event(
    outcome: UsageFetch, last_limits: tuple[UsageLimit, ...], now: datetime
) -> UsageChanged:
    if isinstance(outcome, UsageReport):
        return UsageChanged(limits=outcome.limits)
    if isinstance(outcome, UsageRateLimited):
        retry_at = now + next_delay(outcome)
        return UsageChanged(limits=last_limits, status="rate_limited", retry_at=retry_at)
    return UsageChanged(limits=last_limits, status="unavailable", detail=outcome.reason)
