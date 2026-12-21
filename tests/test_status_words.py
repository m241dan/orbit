"""Tests of how a session's status is worded."""

from datetime import UTC, datetime

import pytest

from orbit.protocol import PAUSED_FOR_API_UNAVAILABLE, PAUSED_FOR_USAGE_LIMIT, Activity, Usage
from orbit.protocol.status_words import (
    find_coder_wait,
    word_coder_wait,
    word_cost,
    word_ordinal,
    word_pause,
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
