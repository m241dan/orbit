from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import assert_never

from orbit.agent.domain.cron import falls_due, next_due

LONGEST_WAIT = timedelta(minutes=5)


@dataclass(frozen=True)
class TimesRead:
    fired: dict[str, datetime]


@dataclass(frozen=True)
class TimesUnread:
    """``since`` names the triggers fired since opening, whose times replace those kept once
    they're read; until then nothing is kept, so a failed read never loses them."""

    fired: dict[str, datetime]
    since: frozenset[str]


ScheduleTimes = TimesRead | TimesUnread


@dataclass(frozen=True)
class Firing:
    due: tuple[str, ...]
    times: ScheduleTimes


def decide_opening_firing(
    crons: Mapping[str, str], kept: Mapping[str, datetime] | None, now: datetime, zone: tzinfo
) -> Firing:
    """Each trigger come due since its ``kept`` time fires once; one with no kept time, or every
    one when ``kept`` is ``None`` as it couldn't be read, is first seen and fires nothing."""
    return decide_wake_firing(
        crons, TimesUnread(dict.fromkeys(crons, now), frozenset()), kept, now, zone
    )


def decide_wake_firing(
    crons: Mapping[str, str],
    times: ScheduleTimes,
    kept: Mapping[str, datetime] | None,
    now: datetime,
    zone: tzinfo,
) -> Firing:
    """While ``times`` are unread, the times ``kept``, once read, are merged in first, as opening
    does; ``kept`` is otherwise ignored."""
    match times:
        case TimesUnread() if kept is not None:
            return _decide_read_firing(crons, _merge_kept_times(crons, times, kept), now, zone)
        case TimesUnread():
            due = find_due_triggers(crons, times.fired, now, zone)
            fired = stamp_fired(times.fired, due, now)
            return Firing(due, TimesUnread(fired, times.since | frozenset(due)))
        case TimesRead():
            return _decide_read_firing(crons, times.fired, now, zone)
        case _:
            assert_never(times)


def _decide_read_firing(
    crons: Mapping[str, str], fired: Mapping[str, datetime], now: datetime, zone: tzinfo
) -> Firing:
    due = find_due_triggers(crons, fired, now, zone)
    return Firing(due, TimesRead(stamp_fired(fired, due, now)))


def _merge_kept_times(
    crons: Mapping[str, str], times: TimesUnread, kept: Mapping[str, datetime]
) -> dict[str, datetime]:
    return {
        name: kept[name] if name in kept and name not in times.since else times.fired[name]
        for name in crons
    }


def find_due_triggers(
    crons: Mapping[str, str], fired: Mapping[str, datetime], now: datetime, zone: tzinfo
) -> tuple[str, ...]:
    return tuple(name for name, cron in crons.items() if falls_due(cron, fired[name], now, zone))


def stamp_fired(
    fired: Mapping[str, datetime], due: tuple[str, ...], now: datetime
) -> dict[str, datetime]:
    return {**fired, **dict.fromkeys(due, now)}


def measure_wait(
    crons: Mapping[str, str], fired: Mapping[str, datetime], now: datetime, zone: tzinfo
) -> timedelta:
    first = min(next_due(cron, fired[name], zone) for name, cron in crons.items())
    return max(timedelta(), min(first - now, LONGEST_WAIT))
