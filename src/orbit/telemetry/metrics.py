"""Orbit's metrics, recorded from the spans they come from as those end."""

from collections.abc import Callable, Mapping, Sequence

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.metrics import Histogram, Meter
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor
from opentelemetry.util.types import AttributeValue

from orbit.tracing import AttributeKey, CommandOutcomeValue, SpanName

Attributes = Mapping[str, AttributeValue]
"""A span's or a measurement's attributes."""

TOKEN_BUCKETS = [4.0**power for power in range(14)]
"""The bucket boundaries OpenTelemetry's GenAI conventions give ``gen_ai.client.token.usage``:
1, 4, 16 and so on to 4 to the 13th."""

TOKENS = (
    ("input", AttributeKey.GEN_AI_INPUT_TOKENS),
    ("output", AttributeKey.GEN_AI_OUTPUT_TOKENS),
    ("cache_creation", AttributeKey.GEN_AI_CACHE_CREATION_TOKENS),
    ("cache_read", AttributeKey.GEN_AI_CACHE_READ_TOKENS),
)
"""Each kind of token, as ``gen_ai.token.type`` names it, and the span attribute counting it."""

TOOL_CALL_BUCKETS = [0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0]
"""The bucket boundaries of ``orbit.tool.call.duration``, in seconds: from a quick read to a
ten-minute command."""

TOOL_CALL_KEYS = (
    AttributeKey.GEN_AI_TOOL_NAME,
    AttributeKey.TOOL_OUTCOME,
    AttributeKey.ROLE,
    AttributeKey.RUNTIME,
)
"""The attributes of a tool call's metrics, leaving out ``orbit.tool.program``, which is on
spans only."""

SUGGESTIONS = (
    ("made", AttributeKey.REVIEW_SUGGESTIONS),
    ("refused", AttributeKey.REVIEW_REFUSED),
)
"""Each ``orbit.review.outcome`` of a review's suggestions, and the span attribute counting
them."""

DECISION_KEYS = (AttributeKey.COMMAND_TYPE, AttributeKey.DECISION)
"""The attributes of ``orbit.decisions``."""


class MetricsFromSpans(SpanProcessor):
    """Records orbit's metrics with ``meter`` as the spans they come from end: tasks, the
    durations of verification steps, agent processes and tool calls, tool calls, tokens, cost
    in dollars and credits, review suggestions and the decisions accepted commands make."""

    def __init__(self, meter: Meter) -> None:
        self._tasks = meter.create_counter(
            "orbit.tasks", unit="{task}", description="Task runs through the work lane."
        )
        self._steps = meter.create_histogram(
            "orbit.verify.step.duration", unit="s", description="How long verification steps ran."
        )
        self._agents = meter.create_histogram(
            "orbit.agent.duration", unit="s", description="How long agent processes ran."
        )
        self._tokens = meter.create_histogram(
            "gen_ai.client.token.usage",
            unit="{token}",
            description="Tokens used by tasks, planner turns and reviews.",
            explicit_bucket_boundaries_advisory=TOKEN_BUCKETS,
        )
        self._cost = meter.create_counter(
            "orbit.cost", unit="USD", description="What tasks, planner turns and reviews cost."
        )
        self._credits = meter.create_counter(
            "orbit.credits",
            unit="{credit}",
            description="What tasks, planner turns and reviews cost in credits.",
        )
        self._suggestions = meter.create_counter(
            "orbit.review.suggestions",
            unit="{suggestion}",
            description="Suggestions reviews made, queued as tasks or refused.",
        )
        self._tool_calls = meter.create_counter(
            "orbit.tool.calls", unit="{call}", description="Tool calls agents made."
        )
        self._tool_call_durations = meter.create_histogram(
            "orbit.tool.call.duration",
            unit="s",
            description="How long agents' tool calls ran.",
            explicit_bucket_boundaries_advisory=TOOL_CALL_BUCKETS,
        )
        self._decisions = meter.create_counter(
            "orbit.decisions", unit="{decision}", description="Decisions accepted commands made."
        )
        self._recorders: dict[str, Callable[[ReadableSpan, Context], None]] = {
            SpanName.TASK: self._record_task,
            SpanName.VERIFY_STEP: self._record_step,
            SpanName.AGENT_PROCESS: self._record_agent,
            SpanName.PLANNER_TURN: self._record_turn,
            SpanName.REVIEW: self._record_review,
            SpanName.TOOL_CALL: self._record_tool_call,
            SpanName.COMMAND: self._record_decision,
        }

    def on_end(self, span: ReadableSpan) -> None:
        """Record the metrics ``span`` is a source of, if any."""
        recorder = self._recorders.get(span.name)
        if recorder is not None:
            recorder(span, _build_span_context(span))

    def _record_task(self, span: ReadableSpan, context: Context) -> None:
        attributes = span.attributes or {}
        keys = (AttributeKey.TASK_STATUS, AttributeKey.ROLE, AttributeKey.WORKSPACE_ID)
        self._tasks.add(1, _pick(attributes, keys), context)
        self._record_usage(attributes, context)

    def _record_step(self, span: ReadableSpan, context: Context) -> None:
        keys = (AttributeKey.VERIFY_STEP_NAME, AttributeKey.VERIFY_STEP_RESULT)
        _record_duration(self._steps, span, keys, context)

    def _record_agent(self, span: ReadableSpan, context: Context) -> None:
        _record_duration(self._agents, span, (AttributeKey.ROLE, AttributeKey.RUNTIME), context)

    def _record_tool_call(self, span: ReadableSpan, context: Context) -> None:
        self._tool_calls.add(1, _pick(span.attributes or {}, TOOL_CALL_KEYS), context)
        _record_duration(self._tool_call_durations, span, TOOL_CALL_KEYS, context)

    def _record_decision(self, span: ReadableSpan, context: Context) -> None:
        attributes = span.attributes or {}
        accepted = attributes.get(AttributeKey.COMMAND_OUTCOME) == CommandOutcomeValue.ACCEPTED
        if accepted and AttributeKey.DECISION in attributes:
            self._decisions.add(1, _pick(attributes, DECISION_KEYS), context)

    def _record_turn(self, span: ReadableSpan, context: Context) -> None:
        self._record_usage(span.attributes or {}, context)

    def _record_review(self, span: ReadableSpan, context: Context) -> None:
        attributes = span.attributes or {}
        self._record_usage(attributes, context)
        role = _pick(attributes, (AttributeKey.ROLE,))
        for outcome, key in SUGGESTIONS:
            count = _amount(attributes, key)
            if count > 0:
                self._suggestions.add(
                    count, {**role, AttributeKey.REVIEW_OUTCOME: outcome}, context
                )

    def _record_usage(self, attributes: Attributes, context: Context) -> None:
        """Record the tokens and cost ``attributes`` count, each kind of token apart, and
        dollars apart from credits, in ``context``."""
        model = _pick(attributes, (AttributeKey.GEN_AI_REQUEST_MODEL, AttributeKey.ROLE))
        for kind, key in TOKENS:
            count = _amount(attributes, key)
            if count > 0:
                self._tokens.record(count, {**model, AttributeKey.GEN_AI_TOKEN_TYPE: kind}, context)
        for counter, key in (
            (self._cost, AttributeKey.COST_USD),
            (self._credits, AttributeKey.COST_CREDITS),
        ):
            cost = _amount(attributes, key)
            if cost > 0:
                counter.add(cost, model, context)


def _build_span_context(span: ReadableSpan) -> Context:
    """The context whose current span is ``span``, for the exemplars recorded from it; an empty
    one, naming no span, if ``span`` has no span context."""
    # Orbit keeps its own current span, not OpenTelemetry's, and a span has left the current
    # context by the time it ends, so the recordings name the span through a context of their
    # own; without one, their exemplars would name no span.
    if span.context is None:
        return Context()
    return trace.set_span_in_context(trace.NonRecordingSpan(span.context), Context())


def _record_duration(
    histogram: Histogram, span: ReadableSpan, keys: Sequence[str], context: Context
) -> None:
    """Record how long ``span`` ran, in seconds, in ``histogram``, with its attributes at
    ``keys``, in ``context``; nothing if it lacks a time."""
    if span.start_time is None or span.end_time is None:
        return
    seconds = (span.end_time - span.start_time) / 1e9
    histogram.record(seconds, _pick(span.attributes or {}, keys), context)


def _pick(attributes: Attributes, keys: Sequence[str]) -> dict[str, AttributeValue]:
    """Those of ``attributes`` at ``keys``, leaving out the ones it lacks."""
    return {key: attributes[key] for key in keys if key in attributes}


def _amount(attributes: Attributes, key: str) -> float:
    """The number ``attributes`` has at ``key``; 0 if it has none."""
    value = attributes.get(key)
    return value if isinstance(value, int | float) else 0
