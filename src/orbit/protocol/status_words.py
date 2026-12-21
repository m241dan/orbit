"""How a session's status is worded where a frontend lists sessions: whether it's active, what
it waits for, why and until when it's paused, and what it cost. Written once for ``orbit
status`` and any frontend that shows the same."""

from collections.abc import Sequence
from datetime import datetime, tzinfo

from orbit.protocol import (
    DEFAULT_RUNTIME,
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_USAGE_LIMIT,
    Activity,
    PauseReason,
    Usage,
)

ACTIVE_NOTE = "active"
"""What the session a workspace runs says of itself."""

NO_COST = "$0.00"
"""What a usage that cost nothing shows for its cost."""

CODER_WAIT = "waiting for a coder"
"""A wait for a coder, in words, where nothing more is known about it."""

PAUSED_PREFIX = "run paused"

# What a paused run says of why it's paused, by reason, with the runtime it's paused on, before
# the time it starts again.
PAUSED_REASONS = {
    PAUSED_FOR_API_UNAVAILABLE: ": {runtime}'s API isn't answering; trying again at",
    PAUSED_FOR_USAGE_LIMIT: ": usage limit on {runtime}; starts again at",
}
PAUSED_UNKNOWN = "; starts again at"


def find_coder_wait(activity: Sequence[Activity]) -> Activity | None:
    """The wait for a coder in ``activity``, if its task run waits for one."""
    return next((each for each in activity if each.kind == "waiting_for_coder"), None)


def word_ordinal(number: int) -> str:
    """``number`` as an ordinal: ``1st``, ``2nd``, ``3rd``, ``4th``, ``11th``, ``21st``."""
    suffixes = {1: "st", 2: "nd", 3: "rd"}
    teen = number % 100 in (11, 12, 13)
    suffix = "th" if teen else suffixes.get(number % 10, "th")
    return f"{number}{suffix}"


def word_coder_wait(position: int | None) -> str:
    """A wait for a coder at ``position`` in line, in words: ``waiting for a coder: 2nd in
    line``, ``next in line`` at 1, and just ``waiting for a coder`` without a position."""
    if position is None:
        return CODER_WAIT
    place = "next" if position == 1 else word_ordinal(position)
    return f"{CODER_WAIT}: {place} in line"


def word_pause(
    until: datetime, reason: PauseReason | None, runtime: str | None, zone: tzinfo | None = None
) -> str:
    """What a run paused for ``reason`` on ``runtime``, the protocol's default runtime if none
    is given, says of itself, starting again at ``until``, a time in ``zone`` (the local one by
    default)."""
    words = PAUSED_REASONS.get(reason or "", PAUSED_UNKNOWN)
    named = words.format(runtime=runtime or DEFAULT_RUNTIME)
    return f"{PAUSED_PREFIX}{named} {until.astimezone(zone):%H:%M}"


def word_cost(usage: Usage) -> str:
    """What ``usage`` cost, in what it has: dollars (``$1.20``), credits (``0.62 credits``) or
    both (``$1.20 · 0.62 credits``); empty when it has neither."""
    dollars = [f"${usage.cost_usd:.2f}"] if usage.cost_usd > 0 else []
    credits = [f"{usage.credits:.2f} credits"] if usage.credits > 0 else []
    return " · ".join(dollars + credits)
