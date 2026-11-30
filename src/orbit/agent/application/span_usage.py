"""What a span records of what its work cost, in OpenTelemetry's GenAI terms where they fit."""

from orbit.protocol import Usage
from orbit.tracing import AttributeKey, AttributeValue


def usage_attributes(usage: Usage) -> dict[str, AttributeValue]:
    """The attributes recording ``usage``: its tokens of each kind, its cost in dollars and, if
    it spent any, its credits."""
    credits: dict[str, AttributeValue] = {AttributeKey.COST_CREDITS: usage.credits}
    return {
        AttributeKey.GEN_AI_INPUT_TOKENS: usage.input_tokens,
        AttributeKey.GEN_AI_OUTPUT_TOKENS: usage.output_tokens,
        AttributeKey.GEN_AI_CACHE_CREATION_TOKENS: usage.cache_creation_input_tokens,
        AttributeKey.GEN_AI_CACHE_READ_TOKENS: usage.cache_read_input_tokens,
        AttributeKey.COST_USD: usage.cost_usd,
        **(credits if usage.credits > 0 else {}),
    }
