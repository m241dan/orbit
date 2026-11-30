"""The metrics recorded as spans end, read through an in-memory metric reader."""

from typing import Any

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    DataPointT,
    Histogram,
    HistogramDataPoint,
    InMemoryMetricReader,
    Metric,
    NumberDataPoint,
    Sum,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Span
from opentelemetry.util.types import Attributes, AttributeValue

from orbit.telemetry.metrics import MetricsFromSpans
from orbit.telemetry.otel import otel_telemetry
from orbit.tracing import AttributeKey, CommandOutcomeValue, SpanName
from tests.telemetry_helpers import Traced

START = 1_000_000_000_000
"""When each span starts, in nanoseconds."""

Point = tuple[dict[str, Any], float]
"""A metric's point: its attributes and its value, a histogram's the sum of its one record."""


def _value(point: DataPointT) -> float:
    """``point``'s value: a number's own, or the sum of a histogram's one record."""
    if isinstance(point, NumberDataPoint):
        return point.value
    assert isinstance(point, HistogramDataPoint) and point.count == 1
    return point.sum


def _point(point: DataPointT) -> Point:
    """``point``'s attributes and value."""
    return dict(point.attributes or {}), _value(point)


class Recorded:
    """Spans ended through a tracer that records metrics from them, read in memory."""

    def __init__(self) -> None:
        self.reader = InMemoryMetricReader()
        meters = MeterProvider(metric_readers=[self.reader])
        self.processor = MetricsFromSpans(meters.get_meter("orbit"))
        provider = TracerProvider()
        provider.add_span_processor(self.processor)
        self._tracer = provider.get_tracer("tests")

    def end(self, name: str, attributes: Attributes = None, seconds: float = 1.0) -> Span:
        """The span called ``name`` with ``attributes``, ended ``seconds`` after it started."""
        span = self._tracer.start_span(name, attributes=attributes, start_time=START)
        span.end(end_time=START + int(seconds * 1e9))
        return span

    def metrics(self) -> list[Metric]:
        """Every metric recorded."""
        data = self.reader.get_metrics_data()
        if data is None:
            return []
        scopes = [scope for resource in data.resource_metrics for scope in resource.scope_metrics]
        return [metric for scope in scopes for metric in scope.metrics]

    def metric(self, name: str) -> Metric:
        """The metric called ``name``."""
        [metric] = [metric for metric in self.metrics() if metric.name == name]
        return metric

    def points(self, name: str) -> list[Point]:
        """The points of the metric called ``name``, none if it has none."""
        metrics = [metric for metric in self.metrics() if metric.name == name]
        return [_point(point) for metric in metrics for point in metric.data.data_points]


@pytest.fixture
def recorded() -> Recorded:
    return Recorded()


def test_a_task_span_counts_the_task_its_tokens_and_cost(recorded: Recorded) -> None:
    recorded.end(
        "orbit.task",
        {
            "orbit.task.id": "t1",
            "orbit.task.status": "completed",
            "orbit.role": "coder",
            "orbit.workspace.id": "w",
            "gen_ai.request.model": "m",
            "gen_ai.usage.input_tokens": 100,
            "gen_ai.usage.output_tokens": 20,
            "gen_ai.usage.cache_creation.input_tokens": 0,
            "gen_ai.usage.cache_read.input_tokens": 0,
            "orbit.cost.usd": 0.5,
        },
    )

    task = {"orbit.task.status": "completed", "orbit.role": "coder", "orbit.workspace.id": "w"}
    assert recorded.points("orbit.tasks") == [(task, 1)]
    usage = {"gen_ai.request.model": "m", "orbit.role": "coder"}
    assert recorded.points("gen_ai.client.token.usage") == [
        ({**usage, "gen_ai.token.type": "input"}, 100),
        ({**usage, "gen_ai.token.type": "output"}, 20),
    ]
    assert recorded.points("orbit.cost") == [(usage, 0.5)]
    assert recorded.points("orbit.credits") == []


def test_a_span_counting_credits_records_them_apart_from_dollars(recorded: Recorded) -> None:
    attributes: dict[str, AttributeValue] = {
        "orbit.role": "coder",
        "gen_ai.request.model": "auto",
        "orbit.cost.credits": 0.62,
    }

    recorded.end("orbit.task", attributes)
    recorded.end("orbit.planner.turn", {"orbit.cost.usd": 0.5, "orbit.cost.credits": 0.25})

    usage = {"gen_ai.request.model": "auto", "orbit.role": "coder"}
    assert recorded.points("orbit.credits") == [(usage, 0.62), ({}, 0.25)]
    assert recorded.points("orbit.cost") == [({}, 0.5)]


def test_each_verify_step_span_records_its_duration_with_its_name_and_result(
    recorded: Recorded,
) -> None:
    passed = {"orbit.verify.step.name": "Unit tests", "orbit.verify.step.result": "passed"}
    failed = {"orbit.verify.step.name": "Ruff lint", "orbit.verify.step.result": "failed"}

    recorded.end("orbit.verify.step", passed, seconds=2.5)
    recorded.end("orbit.verify.step", failed, seconds=0.25)

    assert recorded.points("orbit.verify.step.duration") == [(passed, 2.5), (failed, 0.25)]


def test_an_agent_process_span_records_its_duration_with_its_role_and_runtime(
    recorded: Recorded,
) -> None:
    attributes: dict[str, AttributeValue] = {
        "orbit.agent.id": "agent-3",
        "orbit.role": "coder",
        "orbit.runtime": "claude",
        "orbit.agent.turns": 4,
    }

    recorded.end("orbit.agent.process", attributes, seconds=90)

    assert recorded.points("orbit.agent.duration") == [
        ({"orbit.role": "coder", "orbit.runtime": "claude"}, 90)
    ]


def test_a_tool_call_span_counts_the_call_and_records_its_duration_without_its_program(
    recorded: Recorded,
) -> None:
    call: dict[str, AttributeValue] = {
        "gen_ai.tool.name": "Bash",
        "orbit.tool.outcome": "error",
        "orbit.role": "coder",
        "orbit.runtime": "claude",
    }

    recorded.end(
        "orbit.tool.call",
        {**call, "gen_ai.tool.call.id": "c1", "orbit.tool.program": "uv"},
        seconds=2.5,
    )

    assert recorded.points("orbit.tool.calls") == [(call, 1)]
    assert recorded.points("orbit.tool.call.duration") == [(call, 2.5)]


def test_an_accepted_command_with_a_decision_counts_it_by_type_and_decision(
    recorded: Recorded,
) -> None:
    recorded.end(
        "orbit.command",
        {
            "orbit.command.type": "decide_tool_call",
            "orbit.command.outcome": "accepted",
            "orbit.decision": "deny",
            "orbit.tool_call.id": 4,
        },
    )

    assert recorded.points("orbit.decisions") == [
        ({"orbit.command.type": "decide_tool_call", "orbit.decision": "deny"}, 1)
    ]


def test_spans_named_with_the_shared_vocabulary_count_tool_calls_decisions_and_agents(
    recorded: Recorded,
) -> None:
    agent: dict[str, AttributeValue] = {AttributeKey.ROLE: "coder", AttributeKey.RUNTIME: "claude"}
    call = {"gen_ai.tool.name": "Bash", AttributeKey.TOOL_OUTCOME: "ok", **agent}
    decision = {AttributeKey.COMMAND_TYPE: "decide_tool_call", AttributeKey.DECISION: "allow"}
    outcome = {AttributeKey.COMMAND_OUTCOME: CommandOutcomeValue.ACCEPTED}

    recorded.end(SpanName.TOOL_CALL, call)
    recorded.end(SpanName.COMMAND, {**decision, **outcome})
    recorded.end(SpanName.AGENT_PROCESS, {AttributeKey.AGENT_ID: "agent-3", **agent})

    assert recorded.points("orbit.tool.calls") == [(call, 1)]
    assert recorded.points("orbit.decisions") == [(decision, 1)]
    assert recorded.points("orbit.agent.duration") == [(agent, 1.0)]


@pytest.mark.parametrize(
    "attributes",
    [
        {
            "orbit.command.type": "accept_task",
            "orbit.command.outcome": "refused",
            "orbit.decision": "accepted",
        },
        {"orbit.command.type": "send_message", "orbit.command.outcome": "accepted"},
        {"orbit.command.type": "accept_task", "orbit.decision": "accepted"},
    ],
)
def test_a_command_refused_unfinished_or_without_a_decision_counts_no_decision(
    recorded: Recorded, attributes: dict[str, AttributeValue]
) -> None:
    recorded.end("orbit.command", attributes)

    assert recorded.points("orbit.decisions") == []


def test_a_review_span_counts_its_suggestions_made_and_refused(recorded: Recorded) -> None:
    recorded.end(
        "orbit.review",
        {"orbit.role": "reviewer", "orbit.review.suggestions": 3, "orbit.review.refused": 1},
    )

    assert recorded.points("orbit.review.suggestions") == [
        ({"orbit.role": "reviewer", "orbit.review.outcome": "made"}, 3),
        ({"orbit.role": "reviewer", "orbit.review.outcome": "refused"}, 1),
    ]


def test_a_review_records_every_kind_of_token_and_its_cost(recorded: Recorded) -> None:
    recorded.end(
        "orbit.review",
        {
            "orbit.role": "super-reviewer",
            "gen_ai.request.model": "m",
            "gen_ai.usage.input_tokens": 1,
            "gen_ai.usage.output_tokens": 2,
            "gen_ai.usage.cache_creation.input_tokens": 3,
            "gen_ai.usage.cache_read.input_tokens": 4,
            "orbit.cost.usd": 0.25,
        },
    )

    usage = {"gen_ai.request.model": "m", "orbit.role": "super-reviewer"}
    assert recorded.points("gen_ai.client.token.usage") == [
        ({**usage, "gen_ai.token.type": "input"}, 1),
        ({**usage, "gen_ai.token.type": "output"}, 2),
        ({**usage, "gen_ai.token.type": "cache_creation"}, 3),
        ({**usage, "gen_ai.token.type": "cache_read"}, 4),
    ]
    assert recorded.points("orbit.cost") == [(usage, 0.25)]


def test_a_planner_turn_records_its_tokens_and_cost_without_a_role(recorded: Recorded) -> None:
    recorded.end(
        "orbit.planner.turn",
        {
            "gen_ai.request.model": "p",
            "gen_ai.usage.output_tokens": 7,
            "orbit.cost.usd": 0.125,
            "orbit.planner.drafts": 2,
        },
    )

    assert recorded.points("gen_ai.client.token.usage") == [
        ({"gen_ai.request.model": "p", "gen_ai.token.type": "output"}, 7)
    ]
    assert recorded.points("orbit.cost") == [({"gen_ai.request.model": "p"}, 0.125)]


def test_spans_missing_attributes_record_without_them(recorded: Recorded) -> None:
    recorded.end("orbit.task")
    recorded.end("orbit.verify.step", seconds=3)
    recorded.end("orbit.agent.process", seconds=4)
    recorded.end("orbit.review", {"orbit.review.suggestions": 2})
    recorded.end("orbit.tool.call", seconds=5)

    assert recorded.points("orbit.tasks") == [({}, 1)]
    assert recorded.points("orbit.tool.calls") == [({}, 1)]
    assert recorded.points("orbit.tool.call.duration") == [({}, 5)]
    assert recorded.points("orbit.verify.step.duration") == [({}, 3)]
    assert recorded.points("orbit.agent.duration") == [({}, 4)]
    assert recorded.points("orbit.review.suggestions") == [({"orbit.review.outcome": "made"}, 2)]
    assert recorded.points("gen_ai.client.token.usage") == []
    assert recorded.points("orbit.cost") == []


def test_zero_counts_are_not_recorded(recorded: Recorded) -> None:
    recorded.end(
        "orbit.review",
        {
            "orbit.role": "reviewer",
            "orbit.review.suggestions": 0,
            "orbit.review.refused": 0,
            "gen_ai.usage.input_tokens": 0,
            "gen_ai.usage.output_tokens": 0,
            "orbit.cost.usd": 0.0,
            "orbit.cost.credits": 0.0,
        },
    )

    assert recorded.metrics() == []


def test_counts_that_arent_numbers_are_not_recorded(recorded: Recorded) -> None:
    recorded.end(
        "orbit.planner.turn", {"gen_ai.usage.input_tokens": "many", "orbit.cost.usd": "lots"}
    )

    assert recorded.metrics() == []


@pytest.mark.parametrize(
    "name", ["orbit.command", "orbit.task.run", "orbit.agent.request", "orbit.startup_check"]
)
def test_other_spans_record_nothing(recorded: Recorded, name: str) -> None:
    recorded.end(name, {"orbit.role": "coder", "gen_ai.usage.input_tokens": 5})

    assert recorded.metrics() == []


@pytest.mark.parametrize("name", ["orbit.verify.step", "orbit.agent.process"])
def test_a_span_without_its_times_records_no_duration(recorded: Recorded, name: str) -> None:
    recorded.processor.on_end(ReadableSpan(name=name))

    assert recorded.metrics() == []


def test_a_tool_call_span_without_its_times_counts_the_call_but_no_duration(
    recorded: Recorded,
) -> None:
    recorded.processor.on_end(ReadableSpan(name="orbit.tool.call"))

    assert recorded.points("orbit.tool.calls") == [({}, 1)]
    assert recorded.points("orbit.tool.call.duration") == []


def _every_metric(recorded: Recorded) -> dict[str, Span]:
    """The span ended for each metric's name, ending spans that record each metric once."""
    usage = {"gen_ai.usage.input_tokens": 10, "orbit.cost.usd": 0.1, "orbit.cost.credits": 0.2}
    task = recorded.end("orbit.task", usage)
    step = recorded.end("orbit.verify.step")
    agent = recorded.end("orbit.agent.process")
    review = recorded.end("orbit.review", {"orbit.review.suggestions": 1})
    call = recorded.end("orbit.tool.call")
    command = recorded.end(
        "orbit.command", {"orbit.command.outcome": "accepted", "orbit.decision": "accepted"}
    )
    return {
        "orbit.tasks": task,
        "orbit.verify.step.duration": step,
        "orbit.agent.duration": agent,
        "gen_ai.client.token.usage": task,
        "orbit.cost": task,
        "orbit.credits": task,
        "orbit.review.suggestions": review,
        "orbit.tool.calls": call,
        "orbit.tool.call.duration": call,
        "orbit.decisions": command,
    }


METRIC_NAMES = [
    "orbit.tasks",
    "orbit.verify.step.duration",
    "orbit.agent.duration",
    "gen_ai.client.token.usage",
    "orbit.cost",
    "orbit.credits",
    "orbit.review.suggestions",
    "orbit.tool.calls",
    "orbit.tool.call.duration",
    "orbit.decisions",
]
"""The name of each metric recorded from spans."""


@pytest.mark.parametrize(
    ("name", "kind", "unit"),
    [
        ("orbit.tasks", Sum, "{task}"),
        ("orbit.verify.step.duration", Histogram, "s"),
        ("orbit.agent.duration", Histogram, "s"),
        ("gen_ai.client.token.usage", Histogram, "{token}"),
        ("orbit.cost", Sum, "USD"),
        ("orbit.credits", Sum, "{credit}"),
        ("orbit.review.suggestions", Sum, "{suggestion}"),
        ("orbit.tool.calls", Sum, "{call}"),
        ("orbit.tool.call.duration", Histogram, "s"),
        ("orbit.decisions", Sum, "{decision}"),
    ],
)
def test_each_metric_has_its_kind_and_unit(
    recorded: Recorded, name: str, kind: type[Sum | Histogram], unit: str
) -> None:
    _every_metric(recorded)

    metric = recorded.metric(name)

    assert isinstance(metric.data, kind)
    assert metric.unit == unit
    assert metric.description
    if isinstance(metric.data, Sum):
        assert metric.data.is_monotonic


@pytest.mark.parametrize("name", METRIC_NAMES)
def test_each_point_carries_one_exemplar_naming_the_span_it_was_recorded_from(
    recorded: Recorded, name: str
) -> None:
    spans = _every_metric(recorded)

    points = recorded.metric(name).data.data_points

    context = spans[name].get_span_context()
    assert points and context.trace_id and context.span_id
    assert [[(e.trace_id, e.span_id) for e in point.exemplars] for point in points] == [
        [(context.trace_id, context.span_id)] for _ in points
    ]


def test_token_usage_has_the_genai_conventions_buckets(recorded: Recorded) -> None:
    _every_metric(recorded)

    [point] = recorded.metric("gen_ai.client.token.usage").data.data_points

    assert isinstance(point, HistogramDataPoint)
    assert tuple(point.explicit_bounds) == (
        1,
        4,
        16,
        64,
        256,
        1024,
        4096,
        16384,
        65536,
        262144,
        1048576,
        4194304,
        16777216,
        67108864,
    )


def test_tool_call_duration_has_buckets_from_a_twentieth_of_a_second_to_ten_minutes(
    recorded: Recorded,
) -> None:
    _every_metric(recorded)

    [point] = recorded.metric("orbit.tool.call.duration").data.data_points

    assert isinstance(point, HistogramDataPoint)
    assert tuple(point.explicit_bounds) == (
        0.05,
        0.1,
        0.25,
        0.5,
        1,
        2.5,
        5,
        10,
        30,
        60,
        120,
        300,
        600,
    )


def test_the_other_durations_keep_the_sdks_default_buckets(recorded: Recorded) -> None:
    _every_metric(recorded)

    [step] = recorded.metric("orbit.verify.step.duration").data.data_points
    [agent] = recorded.metric("orbit.agent.duration").data.data_points

    assert isinstance(step, HistogramDataPoint) and isinstance(agent, HistogramDataPoint)
    assert step.explicit_bounds[0] == 0 and step.explicit_bounds[-1] == 10000
    assert agent.explicit_bounds == step.explicit_bounds


def test_telemetry_records_metrics_from_its_spans_describing_its_resource() -> None:
    reader = InMemoryMetricReader()
    resource = Resource.create({"service.name": "orbit-tests"})
    telemetry = otel_telemetry(InMemorySpanExporter(), reader, resource)
    with telemetry.span("orbit.task", {"orbit.role": "coder"}):
        pass

    data = reader.get_metrics_data()
    telemetry.close()

    assert data is not None
    [resource_metrics] = data.resource_metrics
    assert resource_metrics.resource.attributes["service.name"] == "orbit-tests"
    [scope] = resource_metrics.scope_metrics
    assert scope.scope.name == "orbit"
    assert [metric.name for metric in scope.metrics] == ["orbit.tasks"]


def _exemplar_ids(traced: Traced, name: str) -> list[tuple[int | None, int | None]]:
    """The trace and span id of each exemplar on the points of the metric called ``name``."""
    points = [point for metric in _metrics(traced, name) for point in metric.data.data_points]
    return [(exemplar.trace_id, exemplar.span_id) for p in points for exemplar in p.exemplars]


def _metrics(traced: Traced, name: str) -> list[Metric]:
    """The metrics called ``name`` that ``traced`` collects now."""
    data = traced.metrics.get_metrics_data()
    assert data is not None
    scopes = [scope for resource in data.resource_metrics for scope in resource.scope_metrics]
    return [metric for scope in scopes for metric in scope.metrics if metric.name == name]


def _ids(span: ReadableSpan) -> tuple[int | None, int | None]:
    """``span``'s trace and span id."""
    assert span.context is not None
    return span.context.trace_id, span.context.span_id


def test_a_verify_step_duration_carries_an_exemplar_naming_its_step_span() -> None:
    traced = Traced()
    with traced.telemetry.span("orbit.verify.step", {"orbit.verify.step.name": "Ruff lint"}):
        pass

    exemplars = _exemplar_ids(traced, "orbit.verify.step.duration")

    [step] = traced.spans("orbit.verify.step")
    assert exemplars == [_ids(step)]


def test_a_task_count_carries_an_exemplar_naming_its_task_span() -> None:
    traced = Traced()
    with traced.telemetry.span("orbit.task", {"orbit.role": "coder"}):
        pass

    exemplars = _exemplar_ids(traced, "orbit.tasks")

    assert exemplars == [_ids(traced.task())]


def test_a_tool_call_count_carries_an_exemplar_naming_its_tool_call_span() -> None:
    traced = Traced()
    with (
        traced.telemetry.span("orbit.task"),
        traced.telemetry.span("orbit.tool.call", {"gen_ai.tool.name": "Read"}),
    ):
        pass

    exemplars = _exemplar_ids(traced, "orbit.tool.calls")

    [call] = traced.spans("orbit.tool.call")
    assert exemplars == [_ids(call)]


def test_gauge_points_carry_no_exemplars_even_read_in_a_span() -> None:
    traced = Traced()
    traced.telemetry.gauges.register("orbit.queue.depth", "{task}", "Waiting.", lambda: [(2, {})])
    with traced.telemetry.span("orbit.task"):
        exemplars = _exemplar_ids(traced, "orbit.queue.depth")
        points = traced.gauge("orbit.queue.depth")

    traced.close()
    assert points == [({}, 2)]
    assert exemplars == []
