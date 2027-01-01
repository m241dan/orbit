from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, assert_never

from orbit.agent.domain.usage_totals import keep_counted_fields, subtract_usage
from orbit.protocol import Usage

TOKEN_KINDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)
MODEL_TOKEN_KINDS = {
    "inputTokens": "input_tokens",
    "outputTokens": "output_tokens",
    "cacheCreationInputTokens": "cache_creation_input_tokens",
    "cacheReadInputTokens": "cache_read_input_tokens",
}


@dataclass(frozen=True)
class FreshTotal:
    pass


@dataclass(frozen=True)
class KnownTotal:
    usage: Usage


@dataclass(frozen=True)
class UnknownTotal:
    pass


type Baseline = FreshTotal | KnownTotal | UnknownTotal

FRESH_TOTAL = FreshTotal()

type RunningCount = Mapping[str, Usage]

NO_RUNNING_COUNT: RunningCount = {}


@dataclass(frozen=True)
class ClaudeSession:
    session_id: str
    baseline: Baseline


def read_claude_total(message: Mapping[str, Any]) -> Usage | None:
    models: Mapping[str, Mapping[str, Any]] = message.get("modelUsage") or {}
    tokens = _sum_model_tokens(models) if models else _read_own_tokens(message)
    cost = message.get("total_cost_usd")
    fields = tokens if cost is None else {**tokens, "cost_usd": cost}
    return Usage(**fields) if fields else None


def read_own_usage(message: Mapping[str, Any]) -> Usage:
    return Usage(**_read_own_tokens(message))


def find_usage_since(total: Usage, baseline: Baseline, own: Usage) -> Usage:
    match baseline:
        case FreshTotal():
            return subtract_usage(total, Usage())
        case KnownTotal(usage):
            return subtract_usage(total, usage)
        case UnknownTotal():
            return keep_counted_fields(own).model_copy(update={"cost_usd": 0.0})
        case unexpected:
            assert_never(unexpected)


def is_unstarted_result(message: Mapping[str, Any]) -> bool:
    return (
        message.get("type") == "result"
        and bool(message.get("is_error"))
        and message.get("num_turns") == 0
        and not message.get("result")
    )


def read_result_total(message: Mapping[str, Any]) -> Usage | None:
    if message.get("type") != "result" or is_unstarted_result(message):
        return None
    return read_claude_total(message)


def find_reported_total(message: Mapping[str, Any], reported: Usage | None) -> Usage | None:
    total = read_result_total(message)
    return reported if total is None else total


def choose_turn_baseline(start: Baseline, reported: Usage | None) -> Baseline:
    return start if reported is None else KnownTotal(reported)


def choose_baseline(session: ClaudeSession | None) -> Baseline:
    return FRESH_TOTAL if session is None else session.baseline


def find_next_session(
    session: ClaudeSession | None, session_id: str | None, total: Usage | None
) -> ClaudeSession | None:
    if session_id is None:
        return session
    if total is not None:
        return ClaudeSession(session_id, KnownTotal(total))
    if session is None:
        return ClaudeSession(session_id, FRESH_TOTAL)
    if session_id == session.session_id:
        return session
    return ClaudeSession(session_id, UnknownTotal())


def choose_session(session: ClaudeSession | None, handle: str | None) -> ClaudeSession | None:
    if handle is None:
        return None
    if session is not None and session.session_id == handle:
        return session
    return ClaudeSession(handle, UnknownTotal())


def count_assistant_usage(count: RunningCount, message: Mapping[str, Any]) -> RunningCount:
    """``count`` with the usage ``message`` reports, if it's an assistant message reporting one,
    kept by its API message's id: the CLI prints each content block of an API message as a
    message of its own carrying that message's usage, and the latest is kept."""
    if message.get("type") != "assistant":
        return count
    body: Mapping[str, Any] = message.get("message") or {}
    tokens = _read_own_tokens(body)
    if not tokens:
        return count
    return {**count, body.get("id") or f"#{len(count)}": Usage(**tokens)}


def find_next_running_count(count: RunningCount, message: Mapping[str, Any]) -> RunningCount:
    if is_unstarted_result(message):
        return count
    if message.get("type") == "result":
        return NO_RUNNING_COUNT
    return count_assistant_usage(count, message)


def sum_running_count(count: RunningCount) -> Usage | None:
    return sum(count.values(), Usage()) if count else None


def _sum_model_tokens(models: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    return {
        kind: sum(model.get(key) or 0 for model in models.values())
        for key, kind in MODEL_TOKEN_KINDS.items()
    }


def _read_own_tokens(message: Mapping[str, Any]) -> dict[str, int]:
    tokens: Mapping[str, Any] = message.get("usage") or {}
    return {kind: tokens[kind] for kind in TOKEN_KINDS if tokens.get(kind) is not None}
