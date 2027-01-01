from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    InMemoryLogRecordExporter,
    LogRecordExporter,
    LogRecordExportResult,
)
from opentelemetry.sdk.metrics.export import (
    Gauge,
    Histogram,
    InMemoryMetricReader,
    Metric,
    MetricsData,
    NumberDataPoint,
    Sum,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from orbit.telemetry.otel import KILOBYTE, LogPipeline, OtelTelemetry, otel_telemetry
from orbit.tracing import (
    Attributes,
    AttributeValue,
    NoTelemetry,
    Severity,
    Span,
    SpanName,
    current_span,
)

_OPENED: list[Traced] = []
"""Every :class:`Traced` made since :func:`close_every_traced` last closed them."""

GaugePoint = tuple[dict[str, object], float]
"""A gauge's or a counter's point: its attributes and its value."""


class Traced:
    """Telemetry exporting its spans and log records to memory, and recording metrics there; its
    log records keep text fields of ``log_field_kb`` KB whole, and redact ``secrets``."""

    def __init__(self, log_field_kb: int = 128, secrets: Mapping[str, str] | None = None) -> None:
        self.exporter = InMemorySpanExporter()
        self.metrics = InMemoryMetricReader()
        self.logs = InMemoryLogRecordExporter()  # type: ignore[no-untyped-call]
        pipeline = LogPipeline(self.logs, log_field_kb * KILOBYTE, secrets or {})
        self.telemetry: OtelTelemetry = otel_telemetry(
            self.exporter,
            self.metrics,
            Resource.create({"service.name": "orbit-tests"}),
            logs=pipeline,
        )

        self._closed = False
        _OPENED.append(self)

    def spans(self, name: str) -> list[ReadableSpan]:
        """The spans called ``name`` exported, closing the telemetry so every span is."""
        self.close()
        return [span for span in self.exporter.get_finished_spans() if span.name == name]

    def records(self, name: str) -> list[ReadableLogRecord]:
        """The log records called ``name`` exported, closing the telemetry so every record is."""
        self.close()
        return [
            record
            for record in self.logs.get_finished_logs()
            if record.log_record.event_name == name
        ]

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self.telemetry.close()

    def gauge(self, name: str) -> list[GaugePoint]:
        gauges = _gauges(_metrics(self.metrics.get_metrics_data()), name)
        return [_point(point) for gauge in gauges for point in gauge.data_points]

    def counter(self, name: str) -> list[GaugePoint]:
        metrics = _metrics(self.metrics.get_metrics_data())
        sums = [metric.data for metric in metrics if metric.name == name]
        return [
            _point(point) for each in sums if isinstance(each, Sum) for point in each.data_points
        ]

    def histogram(self, name: str) -> list[GaugePoint]:
        histograms = _histograms(_metrics(self.metrics.get_metrics_data()), name)
        return [
            (dict(point.attributes or {}), point.count)
            for histogram in histograms
            for point in histogram.data_points
        ]

    def task(self) -> ReadableSpan:
        [task] = self.spans("orbit.task")
        return task

    def command(self, kind: str) -> ReadableSpan:
        commands = self.spans(SpanName.COMMAND)
        [span] = [
            span for span in commands if (span.attributes or {})["orbit.command.type"] == kind
        ]
        return span


def close_every_traced() -> None:
    """Close every :class:`Traced` made since this last ran, so the threads exporting its spans and
    log records don't outlive the test that made it."""
    for traced in _OPENED:
        traced.close()
    _OPENED.clear()


def _metrics(data: MetricsData | None) -> list[Metric]:
    resources = data.resource_metrics if data is not None else []
    scopes = [scope for resource in resources for scope in resource.scope_metrics]
    return [metric for scope in scopes for metric in scope.metrics]


def _gauges(metrics: list[Metric], name: str) -> list[Gauge]:
    data = [metric.data for metric in metrics if metric.name == name]
    return [gauge for gauge in data if isinstance(gauge, Gauge)]


def _histograms(metrics: list[Metric], name: str) -> list[Histogram]:
    data = [metric.data for metric in metrics if metric.name == name]
    return [histogram for histogram in data if isinstance(histogram, Histogram)]


def _point(point: NumberDataPoint) -> GaugePoint:
    return dict(point.attributes or {}), point.value


def linked_to(span: ReadableSpan, target: ReadableSpan) -> bool:
    assert target.context is not None
    return [link.context.span_id for link in span.links] == [target.context.span_id]


def trace_id(span: ReadableSpan) -> int:
    assert span.context is not None
    return int(span.context.trace_id)


def traceparent_of(span: ReadableSpan) -> str:
    context = span.context
    assert context is not None
    return f"00-{context.trace_id:032x}-{context.span_id:016x}-{context.trace_flags:02x}"


def read_attributes(span: ReadableSpan) -> Mapping[str, Any]:
    assert span.attributes is not None
    return span.attributes


TURN_MEMORY_PREFIX = "orbit.turn_memory."


def drop_turn_memory(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """``attributes`` without those of the memory a turn used, which a span current as a turn
    ends gets."""
    return {
        key: value for key, value in attributes.items() if not key.startswith(TURN_MEMORY_PREFIX)
    }


def read_turn_memory(attributes: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in attributes.items() if key.startswith(TURN_MEMORY_PREFIX)}


def is_child_of(child: ReadableSpan, parent: ReadableSpan) -> bool:
    assert child.parent is not None and parent.context is not None
    return bool(child.parent.span_id == parent.context.span_id)


def read_span_ids(span: ReadableSpan) -> tuple[int, int]:
    assert span.context is not None
    return span.context.trace_id, span.context.span_id


def read_record_attributes(record: ReadableLogRecord) -> Mapping[str, Any]:
    return record.log_record.attributes or {}


def read_record_ids(record: ReadableLogRecord) -> tuple[int | None, int | None]:
    return record.log_record.trace_id, record.log_record.span_id


def find_metrics(traced: Traced, name: str) -> list[Metric]:
    data = traced.metrics.get_metrics_data()
    assert data is not None
    scopes = [scope for resource in data.resource_metrics for scope in resource.scope_metrics]
    return [metric for scope in scopes for metric in scope.metrics if metric.name == name]


class FailingLogs(LogRecordExporter):
    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return LogRecordExportResult.FAILURE

    def shutdown(self) -> None: ...

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


type Keeping = Literal["keeps records", "keeps none"]


@dataclass(frozen=True)
class GivenRecord:
    name: str
    body: object
    attributes: dict[str, AttributeValue]
    severity: Severity
    parent: Span | None
    current: Span


class RecordingRecords(NoTelemetry):
    """Telemetry noting in :attr:`given` each log record it's given, kept or not, with the span
    current as it's given, and saying it keeps records as ``keeping`` says."""

    def __init__(self, keeping: Keeping) -> None:
        self.keeping = keeping
        self.given: list[GivenRecord] = []

    @property
    def keeps_records(self) -> bool:
        return self.keeping == "keeps records"

    def record(
        self,
        name: str,
        body: object,
        attributes: Attributes | None = None,
        severity: Severity = "info",
        parent: Span | None = None,
    ) -> None:
        self.given.append(
            GivenRecord(name, body, dict(attributes or {}), severity, parent, current_span())
        )
