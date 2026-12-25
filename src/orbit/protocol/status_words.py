from collections.abc import Sequence
from datetime import datetime, tzinfo

from orbit.protocol import (
    DEFAULT_RUNTIME,
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_HABITAT,
    PAUSED_FOR_USAGE_LIMIT,
    Activity,
    PauseReason,
    Usage,
)
from orbit.protocol.habitats import word_habitat_pause

ACTIVE_NOTE = "active"

NO_COST = "$0.00"

CODER_WAIT = "waiting for a coder"

PAUSED_PREFIX = "run paused"

PAUSED_REASONS = {
    PAUSED_FOR_API_UNAVAILABLE: ": {runtime}'s API isn't answering; trying again at",
    PAUSED_FOR_USAGE_LIMIT: ": usage limit on {runtime}; starts again at",
}
PAUSED_UNKNOWN = "; starts again at"


def find_coder_wait(activity: Sequence[Activity]) -> Activity | None:
    return next((each for each in activity if each.kind == "waiting_for_coder"), None)


def word_ordinal(number: int) -> str:
    suffixes = {1: "st", 2: "nd", 3: "rd"}
    teen = number % 100 in (11, 12, 13)
    suffix = "th" if teen else suffixes.get(number % 10, "th")
    return f"{number}{suffix}"


def word_coder_wait(position: int | None) -> str:
    if position is None:
        return CODER_WAIT
    place = "next" if position == 1 else word_ordinal(position)
    return f"{CODER_WAIT}: {place} in line"


def word_pause(
    until: datetime, reason: PauseReason | None, runtime: str | None, zone: tzinfo | None = None
) -> str:
    words = PAUSED_REASONS.get(reason or "", PAUSED_UNKNOWN)
    named = words.format(runtime=runtime or DEFAULT_RUNTIME)
    return f"{PAUSED_PREFIX}{named} {until.astimezone(zone):%H:%M}"


def word_session_pause(
    until: datetime | None,
    reason: PauseReason | None,
    runtime: str | None,
    needs: Sequence[str],
    zone: tzinfo | None = None,
) -> str | None:
    if reason == PAUSED_FOR_HABITAT:
        return word_habitat_pause(needs)
    if until is None:
        return None
    return word_pause(until, reason, runtime, zone)


def word_cost(usage: Usage) -> str:
    dollars = [f"${usage.cost_usd:.2f}"] if usage.cost_usd > 0 else []
    credits = [f"{usage.credits:.2f} credits"] if usage.credits > 0 else []
    return " · ".join(dollars + credits)
