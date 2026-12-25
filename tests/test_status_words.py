from datetime import UTC, datetime, timedelta, timezone

import pytest

from orbit.protocol import (
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_HABITAT,
    PAUSED_FOR_USAGE_LIMIT,
    Activity,
    PauseReason,
    Usage,
)
from orbit.protocol.status_words import (
    find_coder_wait,
    word_coder_wait,
    word_cost,
    word_ordinal,
    word_pause,
    word_pause_reason,
    word_session_pause,
)

UNTIL = datetime(2026, 12, 21, 18, 2, tzinfo=UTC)


def test_the_wait_for_a_coder_is_found_among_the_activity() -> None:
    wait = Activity(kind="waiting_for_coder", position=2)

    assert find_coder_wait([Activity(kind="planner"), wait]) == wait
    assert find_coder_wait([Activity(kind="planner")]) is None


@pytest.mark.parametrize(
    ("number", "worded"),
    [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (12, "12th"), (21, "21st")],
)
def test_a_number_is_worded_as_an_ordinal(number: int, worded: str) -> None:
    assert word_ordinal(number) == worded


@pytest.mark.parametrize(
    ("position", "worded"),
    [
        (None, "waiting for a coder"),
        (1, "waiting for a coder: next in line"),
        (3, "waiting for a coder: 3rd in line"),
    ],
)
def test_a_wait_for_a_coder_says_its_place_in_line(position: int | None, worded: str) -> None:
    assert word_coder_wait(position) == worded


@pytest.mark.parametrize(
    ("reason", "runtime", "worded"),
    [
        (PAUSED_FOR_USAGE_LIMIT, "kiro", "run paused: usage limit on kiro; starts again at 18:02"),
        (
            PAUSED_FOR_API_UNAVAILABLE,
            None,
            "run paused: claude's API isn't answering; trying again at 18:02",
        ),
        (None, None, "run paused; starts again at 18:02"),
        ("a newer reason", None, "run paused; starts again at 18:02"),
    ],
)
def test_a_pause_says_why_and_when_it_ends(
    reason: str | None, runtime: str | None, worded: str
) -> None:
    assert word_pause(UNTIL, reason, runtime, UTC) == worded


@pytest.mark.parametrize(
    ("reason", "runtime", "worded"),
    [
        (PAUSED_FOR_USAGE_LIMIT, "kiro", "usage limit on kiro"),
        (PAUSED_FOR_USAGE_LIMIT, None, "usage limit on claude"),
        (PAUSED_FOR_API_UNAVAILABLE, "kiro", "kiro's API isn't answering"),
        (PAUSED_FOR_API_UNAVAILABLE, None, "claude's API isn't answering"),
    ],
)
def test_a_known_pause_reason_is_worded_with_its_runtime(
    reason: PauseReason, runtime: str | None, worded: str
) -> None:
    assert word_pause_reason(reason, runtime) == worded


def test_an_unknown_pause_reason_has_no_words() -> None:
    assert word_pause_reason("a newer reason", "kiro") is None


@pytest.mark.parametrize(
    ("usage", "worded"),
    [
        (Usage(cost_usd=1.2), "$1.20"),
        (Usage(credits=0.62), "0.62 credits"),
        (Usage(cost_usd=1.2, credits=0.62), "$1.20 · 0.62 credits"),
        (Usage(), ""),
    ],
)
def test_a_cost_is_worded_in_what_it_has(usage: Usage, worded: str) -> None:
    assert word_cost(usage) == worded


@pytest.mark.parametrize(
    ("until", "reason", "needs", "worded"),
    [
        (
            UNTIL,
            PAUSED_FOR_HABITAT,
            ("protoc",),
            "Run paused: waiting for the habitat to gain protoc",
        ),
        (
            None,
            PAUSED_FOR_HABITAT,
            ("a", "b"),
            "Run paused: waiting for the habitat to gain a and b",
        ),
        (
            UNTIL,
            PAUSED_FOR_USAGE_LIMIT,
            (),
            "run paused: usage limit on claude; starts again at 19:02",
        ),
        (UNTIL, None, (), "run paused; starts again at 19:02"),
        (None, PAUSED_FOR_USAGE_LIMIT, (), None),
        (None, None, (), None),
    ],
)
def test_a_session_pause_is_worded_by_its_kind_in_the_given_zone(
    until: datetime | None, reason: PauseReason | None, needs: tuple[str, ...], worded: str | None
) -> None:
    zone = timezone(timedelta(hours=1))

    assert word_session_pause(until, reason, None, needs, zone) == worded
