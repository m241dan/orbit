from collections.abc import Mapping
from typing import Any

from orbit.agent.domain.usage_totals import counted, earlier_spend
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
        return counted(own).model_copy(update={"cost_usd": 0.0})
    return earlier_spend(total, last)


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


def choose_start_total(resume: str | None, kept: Usage | None) -> Usage | None:
    return kept if resume else FRESH_TOTAL


def _sum_model_tokens(models: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    return {
        kind: sum(model.get(key) or 0 for model in models.values())
        for key, kind in MODEL_TOKEN_KINDS.items()
    }


def _read_own_tokens(message: Mapping[str, Any]) -> dict[str, int]:
    tokens: Mapping[str, Any] = message.get("usage") or {}
    return {kind: tokens[kind] for kind in TOKEN_KINDS if tokens.get(kind) is not None}
