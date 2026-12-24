from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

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
FRESH_TOTAL = Usage()


@dataclass(frozen=True)
class ClaudeSession:
    session_id: str
    total: Usage | None


def read_claude_total(message: Mapping[str, Any]) -> Usage | None:
    models: Mapping[str, Mapping[str, Any]] = message.get("modelUsage") or {}
    tokens = _sum_model_tokens(models) if models else _read_own_tokens(message)
    cost = message.get("total_cost_usd")
    fields = tokens if cost is None else {**tokens, "cost_usd": cost}
    return Usage(**fields) if fields else None


def read_own_usage(message: Mapping[str, Any]) -> Usage:
    return Usage(**_read_own_tokens(message))


def find_usage_since(total: Usage, last: Usage | None, own: Usage) -> Usage:
    if last is None:
        return keep_counted_fields(own).model_copy(update={"cost_usd": 0.0})
    return subtract_usage(total, last)


def is_unstarted_result(message: Mapping[str, Any]) -> bool:
    return (
        message.get("type") == "result"
        and bool(message.get("is_error"))
        and message.get("num_turns") == 0
        and not message.get("result")
    )


def find_next_total(message: Mapping[str, Any], last: Usage | None) -> Usage | None:
    if message.get("type") != "result" or is_unstarted_result(message):
        return last
    total = read_claude_total(message)
    return last if total is None else total


def choose_start_total(session: ClaudeSession | None) -> Usage | None:
    return FRESH_TOTAL if session is None else session.total


def find_next_session(
    session: ClaudeSession | None, session_id: str | None, total: Usage | None
) -> ClaudeSession | None:
    if session_id is None:
        return session
    if session is None:
        return ClaudeSession(session_id, FRESH_TOTAL if total is None else total)
    if session_id == session.session_id and total is None:
        return session
    return ClaudeSession(session_id, total)


def choose_session(session: ClaudeSession | None, handle: str | None) -> ClaudeSession | None:
    if handle is None:
        return None
    if session is not None and session.session_id == handle:
        return session
    return ClaudeSession(handle, None)


def _sum_model_tokens(models: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    return {
        kind: sum(model.get(key) or 0 for model in models.values())
        for key, kind in MODEL_TOKEN_KINDS.items()
    }


def _read_own_tokens(message: Mapping[str, Any]) -> dict[str, int]:
    tokens: Mapping[str, Any] = message.get("usage") or {}
    return {kind: tokens[kind] for kind in TOKEN_KINDS if tokens.get(kind) is not None}
