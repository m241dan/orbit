from typing import Any

import pytest

from orbit.agent.domain.claude_usage import (
    FRESH_TOTAL,
    ClaudeSession,
    choose_session,
    choose_start_total,
    find_next_session,
    find_next_total,
    find_usage_since,
    read_claude_total,
    read_own_usage,
)
from orbit.protocol import Usage

OWN_TOKENS = {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 3}
OPUS = {
    "inputTokens": 10,
    "outputTokens": 20,
    "cacheCreationInputTokens": 30,
    "cacheReadInputTokens": 40,
    "costUSD": 1.0,
}
HAIKU = {"inputTokens": 5, "outputTokens": 6, "cacheReadInputTokens": 7}


@pytest.mark.parametrize(
    ("message", "total"),
    [
        (
            {"modelUsage": {"opus": OPUS, "haiku": HAIKU}, "usage": OWN_TOKENS},
            Usage(
                input_tokens=15,
                output_tokens=26,
                cache_creation_input_tokens=30,
                cache_read_input_tokens=47,
            ),
        ),
        (
            {"modelUsage": {"haiku": HAIKU}, "total_cost_usd": 1.5},
            Usage(input_tokens=5, output_tokens=6, cache_read_input_tokens=7, cost_usd=1.5),
        ),
        ({"usage": OWN_TOKENS, "total_cost_usd": 0.5}, Usage(**OWN_TOKENS, cost_usd=0.5)),
        ({"modelUsage": {}, "usage": OWN_TOKENS}, Usage(**OWN_TOKENS)),
        ({"usage": {"input_tokens": None, "output_tokens": 4}}, Usage(output_tokens=4)),
        ({"total_cost_usd": 0.25}, Usage(cost_usd=0.25)),
        ({"usage": {}, "num_turns": 3, "duration_ms": 9}, None),
        ({}, None),
    ],
)
def test_a_results_total_sums_every_models_tokens_or_falls_back_to_its_own(
    message: dict[str, Any], total: Usage | None
) -> None:
    assert read_claude_total(message) == total


@pytest.mark.parametrize(
    ("message", "own"),
    [
        ({"usage": OWN_TOKENS, "modelUsage": {"opus": OPUS}}, Usage(**OWN_TOKENS)),
        ({"total_cost_usd": 2.0}, Usage()),
    ],
)
def test_a_results_own_usage_is_only_its_usage_tokens(message: dict[str, Any], own: Usage) -> None:
    assert read_own_usage(message) == own


TOTAL = Usage(input_tokens=300, output_tokens=50, cost_usd=1.5)
OWN = Usage(input_tokens=7, output_tokens=8, cost_usd=0.75)


@pytest.mark.parametrize(
    ("total", "last", "since"),
    [
        (TOTAL, Usage(), TOTAL),
        (
            TOTAL,
            Usage(input_tokens=100, output_tokens=20, cost_usd=1.0),
            Usage(input_tokens=200, output_tokens=30, cost_usd=0.5),
        ),
        (TOTAL, Usage(input_tokens=400, output_tokens=60, cost_usd=2.0), Usage()),
        (TOTAL, Usage(input_tokens=400, cost_usd=1.0), Usage(output_tokens=50, cost_usd=0.5)),
        (TOTAL, None, Usage(input_tokens=7, output_tokens=8)),
    ],
)
def test_the_usage_since_the_last_total_never_goes_below_zero_and_unknown_last_counts_own(
    total: Usage, last: Usage | None, since: Usage
) -> None:
    assert find_usage_since(total, last, OWN) == since


LAST = Usage(input_tokens=200, cost_usd=2.0)
UNSTARTED = {
    "type": "result",
    "is_error": True,
    "num_turns": 0,
    "usage": {"input_tokens": 0, "output_tokens": 0},
}


@pytest.mark.parametrize(
    ("message", "last", "total"),
    [
        ({"type": "assistant", "total_cost_usd": 9.0}, LAST, LAST),
        (UNSTARTED, LAST, LAST),
        ({"type": "result", "num_turns": 2}, LAST, LAST),
        ({"type": "result", "num_turns": 2}, None, None),
        (
            {"type": "result", "total_cost_usd": 3.0, "usage": {"input_tokens": 260}},
            LAST,
            Usage(input_tokens=260, cost_usd=3.0),
        ),
    ],
)
def test_only_a_started_result_carrying_a_total_replaces_the_last_total(
    message: dict[str, Any], last: Usage | None, total: Usage | None
) -> None:
    assert find_next_total(message, last) == total


@pytest.mark.parametrize(
    ("session", "total"),
    [
        (None, FRESH_TOTAL),
        (ClaudeSession("saved-7", LAST), LAST),
        (ClaudeSession("saved-7", None), None),
    ],
)
def test_a_fresh_conversation_starts_from_zero_and_a_resumed_one_from_the_kept_total(
    session: ClaudeSession | None, total: Usage | None
) -> None:
    assert choose_start_total(session) == total


NEXT = Usage(input_tokens=300, cost_usd=3.0)
SESSION = ClaudeSession("session-1", LAST)


@pytest.mark.parametrize(
    ("session_id", "total", "following"),
    [
        ("session-1", NEXT, ClaudeSession("session-1", NEXT)),
        ("session-1", None, SESSION),
        ("session-2", NEXT, ClaudeSession("session-2", NEXT)),
        ("session-2", None, ClaudeSession("session-2", None)),
        (None, NEXT, SESSION),
        (None, None, SESSION),
    ],
)
def test_a_turn_keeps_its_sessions_total_and_a_new_session_only_the_total_it_reported(
    session_id: str | None, total: Usage | None, following: ClaudeSession
) -> None:
    assert find_next_session(SESSION, session_id, total) == following


@pytest.mark.parametrize(
    ("session_id", "total", "following"),
    [
        ("session-1", NEXT, ClaudeSession("session-1", NEXT)),
        ("session-1", None, ClaudeSession("session-1", FRESH_TOTAL)),
        (None, NEXT, None),
    ],
)
def test_a_fresh_conversations_session_starts_from_zero_unless_it_reported_a_total(
    session_id: str | None, total: Usage | None, following: ClaudeSession | None
) -> None:
    assert find_next_session(None, session_id, total) == following


@pytest.mark.parametrize(
    ("session", "handle", "chosen"),
    [
        (SESSION, "session-1", SESSION),
        (SESSION, "session-2", ClaudeSession("session-2", None)),
        (None, "session-2", ClaudeSession("session-2", None)),
        (SESSION, None, None),
        (None, None, None),
    ],
)
def test_setting_a_conversation_keeps_its_total_only_when_the_session_stays_the_same(
    session: ClaudeSession | None, handle: str | None, chosen: ClaudeSession | None
) -> None:
    assert choose_session(session, handle) == chosen
