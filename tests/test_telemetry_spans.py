"""Spans made through the port, exported by the OpenTelemetry SDK."""

import asyncio
import logging
import threading
import time
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from opentelemetry.sdk.metrics.export import (
    InMemoryMetricReader,
    MetricExporter,
    MetricExportResult,
    MetricReader,
    MetricsData,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from orbit.protocol import (
    PROTOCOL_VERSION,
    CommandEnvelope,
    EventEnvelope,
    Hello,
    Notice,
    trace_carrier,
)
from orbit.telemetry.otel import OtelTelemetry, otel_telemetry
from orbit.tracing import NoSpan, Telemetry, current_span, use_span

RESOURCE = Resource.create({"service.name": "orbit-tests"})


def _telemetry(
    exporter: SpanExporter,
    flush_wait: timedelta = timedelta(seconds=5),
    reader: MetricReader | None = None,
) -> OtelTelemetry:
    return otel_telemetry(exporter, reader or InMemoryMetricReader(), RESOURCE, flush_wait)


def _exported(build: Build) -> dict[str, ReadableSpan]:
    """The spans ``build`` exported, by name, once its telemetry is closed."""
    build.telemetry.close()
    return {span.name: span for span in build.exporter.get_finished_spans()}


class Build:
    """Telemetry exporting to memory."""

    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()
        self.telemetry = _telemetry(self.exporter)


def test_nested_spans_are_parent_and_child_in_one_trace() -> None:
    build = Build()
    with build.telemetry.span("orbit.task"), build.telemetry.span("orbit.task.run"):
        pass

    spans = _exported(build)
    task, run = spans["orbit.task"], spans["orbit.task.run"]
    assert task.parent is None
    assert run.parent is not None and task.context is not None
    assert run.parent.span_id == task.context.span_id
    assert run.context is not None and run.context.trace_id == task.context.trace_id


async def test_a_span_in_a_task_started_in_a_span_is_its_child() -> None:
    build = Build()

    async def run() -> None:
        with build.telemetry.span("orbit.task.run"):
            await asyncio.sleep(0)

    with build.telemetry.span("orbit.task"):
        task = asyncio.create_task(run())
    await task

    spans = _exported(build)
    parent = spans["orbit.task.run"].parent
    task_context = spans["orbit.task"].context
    assert parent is not None and task_context is not None
    assert parent.span_id == task_context.span_id


def test_a_span_outside_any_other_starts_its_own_trace() -> None:
    build = Build()
    with build.telemetry.span("orbit.task"):
        pass
    with build.telemetry.span("orbit.task"):
        pass

    build.telemetry.close()
    first, second = build.exporter.get_finished_spans()
    assert first.parent is None and second.parent is None
    assert first.context is not None and second.context is not None
    assert first.context.trace_id != second.context.trace_id


def test_attributes_and_events_are_recorded_on_the_span() -> None:
    build = Build()
    with build.telemetry.span("orbit.task", {"orbit.task.id": "t1"}) as span:
        span.set(title="Fix it", attempts=2)
        span.set_attributes({"orbit.role": "coder"})
        span.event("orbit.verify.step", {"name": "lint", "result": "passed"})
        span.event("orbit.give_up")

    task = _exported(build)["orbit.task"]
    assert task.attributes == {
        "orbit.task.id": "t1",
        "title": "Fix it",
        "attempts": 2,
        "orbit.role": "coder",
    }
    assert [(event.name, dict(event.attributes or {})) for event in task.events] == [
        ("orbit.verify.step", {"name": "lint", "result": "passed"}),
        ("orbit.give_up", {}),
    ]


def test_an_error_escaping_a_span_marks_it_failed_with_an_exception_event() -> None:
    build = Build()
    with pytest.raises(RuntimeError), build.telemetry.span("orbit.task"):
        raise RuntimeError("merge conflict")

    task = _exported(build)["orbit.task"]
    assert task.status.status_code is StatusCode.ERROR
    assert task.status.description == "merge conflict"
    [event] = task.events
    assert event.name == "exception"
    assert (event.attributes or {})["exception.message"] == "merge conflict"


def test_an_error_without_an_exception_records_no_event() -> None:
    build = Build()
    with build.telemetry.span("orbit.task") as span:
        span.error("gave up")

    task = _exported(build)["orbit.task"]
    assert task.status.status_code is StatusCode.ERROR
    assert task.events == ()


def test_a_started_span_runs_until_ended_and_parents_spans_while_used() -> None:
    build = Build()
    handle = build.telemetry.start("orbit.task")
    with handle.use() as used:
        assert current_span() is used
        with build.telemetry.span("orbit.task.wait"):
            pass
    assert build.exporter.get_finished_spans() == ()
    handle.end()

    spans = _exported(build)
    parent = spans["orbit.task.wait"].parent
    task_context = spans["orbit.task"].context
    assert parent is not None and task_context is not None
    assert parent.span_id == task_context.span_id


HELLO = CommandEnvelope(
    command_id="c1", payload=Hello(client="tests", protocol_version=PROTOCOL_VERSION)
)


def test_an_envelope_carries_the_current_spans_trace_context() -> None:
    build = Build()
    with build.telemetry.span("orbit.command"):
        carried = build.telemetry.carry(HELLO)
    build.telemetry.close()

    [command] = build.exporter.get_finished_spans()
    assert command.context is not None and carried.traceparent is not None
    _, trace_id, span_id, _ = carried.traceparent.split("-")
    assert (int(trace_id, 16), int(span_id, 16)) == (
        command.context.trace_id,
        command.context.span_id,
    )


def test_outside_any_span_an_envelope_carries_no_trace_context() -> None:
    build = Build()

    carried = build.telemetry.carry(HELLO)
    build.telemetry.close()

    assert trace_carrier(carried) == {}


def test_spans_under_a_carried_context_continue_its_trace() -> None:
    sender, receiver = Build(), Build()
    with sender.telemetry.span("orbit.command"):
        carried = sender.telemetry.carry(EventEnvelope(seq=1, payload=Notice(message="hi")))
    with receiver.telemetry.carried(carried).use(), receiver.telemetry.span("orbit.agent.request"):
        pass

    command = _exported(sender)["orbit.command"]
    request = _exported(receiver)["orbit.agent.request"]
    assert request.parent is not None and command.context is not None
    assert request.parent.span_id == command.context.span_id
    assert request.parent.is_remote


def test_an_envelope_without_trace_context_parents_nothing() -> None:
    build = Build()
    with build.telemetry.carried(HELLO).use(), build.telemetry.span("orbit.command"):
        pass

    assert _exported(build)["orbit.command"].parent is None


def test_a_span_started_under_a_carried_span_is_its_child_in_the_same_trace() -> None:
    sender, receiver = Build(), Build()
    sending: Telemetry = sender.telemetry
    receiving: Telemetry = receiver.telemetry
    with sending.span("orbit.tui.action"):
        carried = sending.carry(HELLO)
    with use_span(receiving.carried(carried)):
        receiving.start("orbit.command").end()

    action = _exported(sender)["orbit.tui.action"]
    command = _exported(receiver)["orbit.command"]
    assert command.parent is not None and action.context is not None
    assert command.parent.span_id == action.context.span_id
    assert command.context is not None
    assert command.context.trace_id == action.context.trace_id


def _ids(span: ReadableSpan) -> tuple[int, int]:
    """The trace and span ids of ``span``."""
    assert span.context is not None
    return span.context.trace_id, span.context.span_id


def _linked(span: ReadableSpan) -> list[tuple[int, int]]:
    """The trace and span ids of each span ``span`` links to, in order."""
    return [(link.context.trace_id, link.context.span_id) for link in span.links]


def test_a_span_started_with_links_links_to_each_in_a_trace_of_its_own() -> None:
    build = Build()
    with build.telemetry.span("orbit.command") as command:
        pass
    with build.telemetry.span("orbit.task") as task:
        pass
    build.telemetry.start("orbit.review", links=[command, task]).end()

    spans = _exported(build)
    review = spans["orbit.review"]
    assert _linked(review) == [_ids(spans["orbit.command"]), _ids(spans["orbit.task"])]
    assert review.parent is None
    assert _ids(review)[0] not in {_ids(spans["orbit.command"])[0], _ids(spans["orbit.task"])[0]}


def test_a_span_block_links_to_its_links() -> None:
    build = Build()
    with build.telemetry.span("orbit.command") as command:
        pass
    with build.telemetry.span("orbit.task", links=[command]):
        pass

    spans = _exported(build)
    assert _linked(spans["orbit.task"]) == [_ids(spans["orbit.command"])]


def test_a_no_op_span_in_links_adds_no_link() -> None:
    build = Build()
    with build.telemetry.span("orbit.command") as command:
        pass
    build.telemetry.start("orbit.task", links=[NoSpan("orbit.command"), command]).end()

    spans = _exported(build)
    assert _linked(spans["orbit.task"]) == [_ids(spans["orbit.command"])]


def test_a_span_links_to_a_carried_span_from_another_process() -> None:
    sender, receiver = Build(), Build()
    with sender.telemetry.span("orbit.command"):
        carried = sender.telemetry.carry(HELLO)
    receiver.telemetry.start("orbit.task", links=[receiver.telemetry.carried(carried)]).end()

    command = _exported(sender)["orbit.command"]
    assert _linked(_exported(receiver)["orbit.task"]) == [_ids(command)]


def test_a_carried_span_from_an_envelope_without_trace_context_adds_no_link() -> None:
    build = Build()
    build.telemetry.start("orbit.task", links=[build.telemetry.carried(HELLO)]).end()

    assert _exported(build)["orbit.task"].links == ()


def test_spans_carry_the_resource() -> None:
    build = Build()
    with build.telemetry.span("orbit.task"):
        pass

    assert _exported(build)["orbit.task"].resource.attributes["service.name"] == "orbit-tests"


class Failing(SpanExporter):
    """An exporter that can't export."""

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return SpanExportResult.FAILURE


class Stuck(SpanExporter):
    """An exporter whose exports hang until released."""

    def __init__(self) -> None:
        self.released = threading.Event()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self.released.wait(10)
        return SpanExportResult.SUCCESS


def test_closing_warns_once_naming_the_spans_that_couldnt_be_exported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry = _telemetry(Failing())
    for _ in range(3):
        with telemetry.span("orbit.task"):
            pass

    with caplog.at_level(logging.WARNING):
        telemetry.close()

    assert [record.getMessage() for record in caplog.records] == [
        "Telemetry dropped 3 spans it couldn't export."
    ]


def test_closing_after_every_span_is_exported_warns_of_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    build = Build()
    with build.telemetry.span("orbit.task"):
        pass

    with caplog.at_level(logging.WARNING):
        build.telemetry.close()

    assert caplog.records == []
    assert len(build.exporter.get_finished_spans()) == 1


def test_closing_waits_no_longer_than_the_flush_time(caplog: pytest.LogCaptureFixture) -> None:
    stuck = Stuck()
    telemetry = _telemetry(stuck, flush_wait=timedelta(seconds=0.2))
    with telemetry.span("orbit.task"):
        pass

    started = time.monotonic()
    with caplog.at_level(logging.WARNING):
        telemetry.close()
    took = time.monotonic() - started
    stuck.released.set()

    assert took < 2
    assert [record.getMessage() for record in caplog.records] == [
        "Telemetry dropped 1 spans it couldn't export."
    ]


class Collected(MetricExporter):
    """A metric exporter keeping the metrics' names each export has."""

    def __init__(self) -> None:
        super().__init__()
        self.exports: list[list[str]] = []

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: Any
    ) -> MetricExportResult:
        scopes = [
            scope for resource in metrics_data.resource_metrics for scope in resource.scope_metrics
        ]
        self.exports.append([metric.name for scope in scopes for metric in scope.metrics])
        return MetricExportResult.SUCCESS

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return True

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None:
        """Nothing to shut down."""


class StuckMetrics(Collected):
    """A metric exporter whose exports and shutdown hang until released."""

    def __init__(self) -> None:
        super().__init__()
        self.released = threading.Event()

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: Any
    ) -> MetricExportResult:
        self.released.wait(10)
        return MetricExportResult.SUCCESS

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None:
        self.released.wait(10)


def _periodic(exporter: MetricExporter) -> PeriodicExportingMetricReader:
    """A reader exporting to ``exporter`` once a minute, and as it shuts down."""
    return PeriodicExportingMetricReader(exporter, export_interval_millis=60_000)


def test_closing_exports_the_metrics_not_yet_exported() -> None:
    collected = Collected()
    telemetry = _telemetry(InMemorySpanExporter(), reader=_periodic(collected))
    with telemetry.span("orbit.task"):
        pass

    telemetry.close()

    assert collected.exports == [["orbit.tasks"]]


def test_closing_waits_no_longer_than_the_flush_time_for_metrics() -> None:
    spans, metrics = Stuck(), StuckMetrics()
    telemetry = _telemetry(spans, flush_wait=timedelta(seconds=0.2), reader=_periodic(metrics))
    with telemetry.span("orbit.task"):
        pass

    started = time.monotonic()
    telemetry.close()
    took = time.monotonic() - started
    spans.released.set()
    metrics.released.set()

    assert took < 1
