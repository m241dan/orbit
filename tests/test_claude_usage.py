from functools import reduce
from typing import Any

import pytest

from orbit.agent.domain.claude_usage import (
    NO_RUNNING_COUNT,
    Baseline,
    ClaudeSession,
    FreshTotal,
    KnownTotal,
    RunningCount,
    UnknownTotal,
    choose_baseline,
    choose_session,
    choose_turn_baseline,
    count_assistant_usage,
    find_next_running_count,
    find_next_session,
    find_reported_total,
    find_usage_since,
    read_claude_total,
    read_own_usage,
    sum_running_count,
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
    ("baseline", "since"),
    [
        (FreshTotal(), TOTAL),
        (KnownTotal(Usage()), TOTAL),
        (
            KnownTotal(Usage(input_tokens=100, output_tokens=20, cost_usd=1.0)),
            Usage(input_tokens=200, output_tokens=30, cost_usd=0.5),
        ),
        (KnownTotal(Usage(input_tokens=400, output_tokens=60, cost_usd=2.0)), Usage()),
        (
            KnownTotal(Usage(input_tokens=400, cost_usd=1.0)),
            Usage(output_tokens=50, cost_usd=0.5),
        ),
        (UnknownTotal(), Usage(input_tokens=7, output_tokens=8)),
    ],
)
def test_the_usage_since_the_baseline_never_goes_below_zero_and_an_unknown_one_counts_own(
    baseline: Baseline, since: Usage
) -> None:
    assert find_usage_since(TOTAL, baseline, OWN) == since


LAST = Usage(input_tokens=200, cost_usd=2.0)
NEXT = Usage(input_tokens=300, cost_usd=3.0)
UNSTARTED = {
    "type": "result",
    "is_error": True,
    "num_turns": 0,
    "usage": {"input_tokens": 0, "output_tokens": 0},
}
NOT_A_RESULT = {"type": "assistant", "total_cost_usd": 9.0}
UNTOTALLED = {"type": "result", "num_turns": 2}
TOTALLED = {"type": "result", "total_cost_usd": 3.0, "usage": {"input_tokens": 300}}
BASELINES = [FreshTotal(), KnownTotal(LAST), UnknownTotal()]


@pytest.mark.parametrize(
    ("start", "reported", "baseline"),
    [
        (FreshTotal(), None, FreshTotal()),
        (KnownTotal(LAST), None, KnownTotal(LAST)),
        (UnknownTotal(), None, UnknownTotal()),
        (FreshTotal(), NEXT, KnownTotal(NEXT)),
        (KnownTotal(LAST), NEXT, KnownTotal(NEXT)),
        (UnknownTotal(), NEXT, KnownTotal(NEXT)),
    ],
)
def test_a_turn_counts_from_its_start_until_it_reports_a_total_and_from_that_total_after(
    start: Baseline, reported: Usage | None, baseline: Baseline
) -> None:
    assert choose_turn_baseline(start, reported) == baseline


@pytest.mark.parametrize(
    ("message", "reported", "following"),
    [
        (NOT_A_RESULT, LAST, LAST),
        (UNSTARTED, LAST, LAST),
        (UNTOTALLED, LAST, LAST),
        (UNTOTALLED, None, None),
        (TOTALLED, None, NEXT),
        (TOTALLED, LAST, NEXT),
    ],
)
def test_only_a_started_result_carrying_a_total_replaces_the_reported_total(
    message: dict[str, Any], reported: Usage | None, following: Usage | None
) -> None:
    assert find_reported_total(message, reported) == following


@pytest.mark.parametrize(
    ("session", "baseline"),
    [
        (None, FreshTotal()),
        (ClaudeSession("saved-7", FreshTotal()), FreshTotal()),
        (ClaudeSession("saved-7", KnownTotal(LAST)), KnownTotal(LAST)),
        (ClaudeSession("saved-7", UnknownTotal()), UnknownTotal()),
    ],
)
def test_a_fresh_conversation_starts_from_zero_and_a_resumed_one_from_the_kept_baseline(
    session: ClaudeSession | None, baseline: Baseline
) -> None:
    assert choose_baseline(session) == baseline


@pytest.mark.parametrize("baseline", BASELINES)
@pytest.mark.parametrize(
    ("session_id", "total", "following"),
    [
        ("session-1", NEXT, ClaudeSession("session-1", KnownTotal(NEXT))),
        ("session-2", NEXT, ClaudeSession("session-2", KnownTotal(NEXT))),
        ("session-2", None, ClaudeSession("session-2", UnknownTotal())),
    ],
)
def test_a_reported_total_or_a_new_session_replaces_any_baseline(
    baseline: Baseline, session_id: str, total: Usage | None, following: ClaudeSession
) -> None:
    assert find_next_session(ClaudeSession("session-1", baseline), session_id, total) == following


@pytest.mark.parametrize("baseline", BASELINES)
@pytest.mark.parametrize(("session_id", "total"), [("session-1", None), (None, NEXT), (None, None)])
def test_a_turn_reporting_no_total_for_its_session_or_no_session_keeps_the_session(
    baseline: Baseline, session_id: str | None, total: Usage | None
) -> None:
    session = ClaudeSession("session-1", baseline)
    assert find_next_session(session, session_id, total) == session


@pytest.mark.parametrize(
    ("session_id", "total", "following"),
    [
        ("session-1", NEXT, ClaudeSession("session-1", KnownTotal(NEXT))),
        ("session-1", None, ClaudeSession("session-1", FreshTotal())),
        (None, NEXT, None),
    ],
)
def test_a_fresh_conversations_session_starts_from_zero_unless_it_reported_a_total(
    session_id: str | None, total: Usage | None, following: ClaudeSession | None
) -> None:
    assert find_next_session(None, session_id, total) == following


@pytest.mark.parametrize("baseline", BASELINES)
def test_setting_the_same_conversation_keeps_its_baseline(baseline: Baseline) -> None:
    session = ClaudeSession("session-1", baseline)
    assert choose_session(session, "session-1") == session


@pytest.mark.parametrize("baseline", BASELINES)
def test_setting_another_conversation_makes_its_baseline_unknown(baseline: Baseline) -> None:
    chosen = choose_session(ClaudeSession("session-1", baseline), "session-2")
    assert chosen == ClaudeSession("session-2", UnknownTotal())


@pytest.mark.parametrize(
    ("session", "handle", "chosen"),
    [
        (None, "session-2", ClaudeSession("session-2", UnknownTotal())),
        (ClaudeSession("session-1", KnownTotal(LAST)), None, None),
        (None, None, None),
    ],
)
def test_setting_a_conversation_without_a_session_or_clearing_it(
    session: ClaudeSession | None, handle: str | None, chosen: ClaudeSession | None
) -> None:
    assert choose_session(session, handle) == chosen


MESSAGE_TOKENS = {
    "input_tokens": 3,
    "output_tokens": 4,
    "cache_creation_input_tokens": 5,
    "cache_read_input_tokens": 6,
    "service_tier": "standard",
}


def said(message_id: str | None, tokens: dict[str, Any]) -> dict[str, Any]:
    body = {"model": "claude-opus-5-5", "content": [], "usage": tokens}
    return {
        "type": "assistant",
        "message": body if message_id is None else {**body, "id": message_id},
    }


def count_all(*messages: dict[str, Any]) -> Usage | None:
    count: RunningCount = reduce(count_assistant_usage, messages, NO_RUNNING_COUNT)
    return sum_running_count(count)


def test_a_running_count_sums_every_token_kind_its_assistant_messages_report() -> None:
    assert count_all(said("msg_1", MESSAGE_TOKENS), said("msg_2", {"output_tokens": 10})) == Usage(
        input_tokens=3,
        output_tokens=14,
        cache_creation_input_tokens=5,
        cache_read_input_tokens=6,
    )


def test_a_running_count_keeps_an_api_messages_latest_usage_once_however_many_blocks_print_it() -> (
    None
):
    first, later = said("msg_1", {"output_tokens": 1}), said("msg_1", {"output_tokens": 9})
    assert count_all(first, first, later) == Usage(output_tokens=9)


def test_a_running_count_counts_each_assistant_message_without_an_id_apart() -> None:
    unnamed = said(None, {"input_tokens": 2})
    assert count_all(unnamed, said("msg_1", {"input_tokens": 1}), unnamed) == Usage(input_tokens=5)


@pytest.mark.parametrize(
    "message",
    [
        said("msg_1", {}),
        {"type": "assistant", "message": {"id": "msg_1", "content": []}},
        {"type": "user", "message": {"id": "msg_1", "usage": MESSAGE_TOKENS}},
        {"type": "result", "usage": MESSAGE_TOKENS},
    ],
)
def test_a_running_count_is_none_without_an_assistant_message_reporting_usage(
    message: dict[str, Any],
) -> None:
    assert count_all(message) is None


RUNNING: RunningCount = {"msg_1": Usage(output_tokens=7)}


@pytest.mark.parametrize(
    ("message", "following"),
    [
        (
            {"type": "result", "subtype": "success", "num_turns": 2, "result": "done"},
            NO_RUNNING_COUNT,
        ),
        (
            {"type": "result", "subtype": "error_during_execution", "is_error": True},
            NO_RUNNING_COUNT,
        ),
        (
            {"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 3},
            NO_RUNNING_COUNT,
        ),
        (
            {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "num_turns": 0,
            },
            RUNNING,
        ),
        (
            said("msg_2", {"input_tokens": 2}),
            {**RUNNING, "msg_2": Usage(input_tokens=2)},
        ),
        (said("msg_2", {}), RUNNING),
        ({"type": "system", "subtype": "init", "session_id": "session-1"}, RUNNING),
    ],
)
def test_the_next_running_count_starts_afresh_on_a_started_result_and_counts_assistant_usage(
    message: dict[str, Any], following: RunningCount
) -> None:
    assert find_next_running_count(RUNNING, message) == following
