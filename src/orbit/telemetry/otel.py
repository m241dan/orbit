import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import timedelta

from opentelemetry import trace
from opentelemetry._logs import SeverityNumber
from opentelemetry.context import Context
from opentelemetry.sdk._logs import LoggerProvider, ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    BatchLogRecordProcessor,
    LogRecordExporter,
    LogRecordExportResult,
)
from opentelemetry.sdk.metrics import MeterProvider, TraceBasedExemplarFilter
from opentelemetry.sdk.metrics.export import MetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import Link, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from orbit.protocol import trace_carrier, with_trace_carrier
from orbit.telemetry.gauges import OtelGauges
from orbit.telemetry.log_lines import LogLines, skip_lines
from orbit.telemetry.metrics import MetricsFromSpans
from orbit.telemetry.run import FLUSH_WAIT
from orbit.tracing import (
    Attributes,
    AttributeValue,
    Carrier,
    PreparedRecord,
    Severity,
    Span,
    current_span,
    prepare_record,
    span_block,
    use_span,
)

logger = logging.getLogger(__name__)

_PROPAGATOR = TraceContextTextMapPropagator()

KILOBYTE = 1024

SEVERITIES: dict[Severity, SeverityNumber] = {
    "info": SeverityNumber.INFO,
    "warn": SeverityNumber.WARN,
    "error": SeverityNumber.ERROR,
}


def convert_to_millis(duration: timedelta) -> int:
    return int(duration.total_seconds() * 1000)


class OtelSpan:
    def __init__(self, otel: trace.Span) -> None:
        self.otel = otel

    def set(self, **attributes: AttributeValue) -> None:
        self.otel.set_attributes(attributes)

    def set_attributes(self, attributes: Attributes) -> None:
        self.otel.set_attributes(attributes)

    def event(self, name: str, attributes: Attributes | None = None) -> None:
        self.otel.add_event(name, attributes)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.otel.set_status(Status(StatusCode.ERROR, message))
        if exception is not None:
            self.otel.record_exception(exception)

    def end(self) -> None:
        self.otel.end()

    def use(self) -> AbstractContextManager[Span]:
        return use_span(self)


class OtelTelemetry:
    """Telemetry over ``provider`` and ``meters``; :meth:`close` waits at most ``flush_wait`` for
    what's not yet exported. With ``logs``, orbit's own warning and error log lines are recorded
    too, until :meth:`close`; without, :meth:`record` records nothing."""

    def __init__(
        self,
        provider: TracerProvider,
        meters: MeterProvider,
        counts: ExportCounts,
        flush_wait: timedelta = FLUSH_WAIT,
        logs: OtelLogs | None = None,
    ) -> None:
        self._provider = provider
        self._meters = meters
        self._tracer = provider.get_tracer("orbit")
        self._gauges = OtelGauges(meters.get_meter("orbit"))
        self._counts = counts
        self._flush_wait = flush_wait
        self._logs = logs
        self._hiding = threading.Lock()
        self._hidden: dict[str, str] = {}
        self._lines = LogLines(self.record) if logs is not None else None
        if self._lines is not None:
            self._lines.attach()

    @property
    def hidden(self) -> dict[str, str]:
        with self._hiding:
            return dict(self._hidden)

    def hide(self, value: str, kind: str) -> None:
        with self._hiding:
            self._hidden[value] = kind

    def forget(self, value: str) -> None:
        with self._hiding:
            self._hidden.pop(value, None)

    @property
    def gauges(self) -> OtelGauges:
        return self._gauges

    def span(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> AbstractContextManager[OtelSpan]:
        return span_block(self.start(name, attributes, links))

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> OtelSpan:
        otel = self._tracer.start_span(
            name, context=_context(current_span()), attributes=attributes, links=_links(links)
        )
        return OtelSpan(otel)

    def carry[E: Carrier](self, envelope: E) -> E:
        carrier: dict[str, str] = {}
        _PROPAGATOR.inject(carrier, context=_context(current_span()))
        return with_trace_carrier(envelope, carrier)

    def carried(self, envelope: Carrier) -> OtelSpan:
        context = _PROPAGATOR.extract(trace_carrier(envelope))
        return OtelSpan(trace.get_current_span(context))

    @property
    def keeps_records(self) -> bool:
        return self._logs is not None

    def record(
        self,
        name: str,
        body: object,
        attributes: Attributes | None = None,
        severity: Severity = "info",
        parent: Span | None = None,
    ) -> None:
        if self._logs is None:
            return
        context = _context(current_span() if parent is None else parent)
        record = self._logs.prepare(name, body, attributes or {}, self.hidden)
        self._logs.emit(record, severity, context)

    def close(self) -> None:
        """Export what's not yet exported, side by side, waiting at most the flush time for all,
        then shut down, warning of the spans and log records that couldn't be exported."""
        if self._lines is not None:
            self._lines.detach()
        deadline = time.monotonic() + self._flush_wait.total_seconds()
        flushes = [
            _flushing(self._flush_spans, "spans"),
            _flushing(self._flush_metrics, "metrics"),
            *([_flushing(self._logs.flush, "logs")] if self._logs is not None else []),
        ]
        for flushing in flushes:
            flushing.join(max(deadline - time.monotonic(), 0))
        self._warn_of_drops()

    def _warn_of_drops(self) -> None:
        signals = [
            ("spans", self._counts),
            *([("log records", self._logs.counts)] if self._logs is not None else []),
        ]
        for what, counts in signals:
            if counts.dropped:
                logger.warning("Telemetry dropped %d %s it couldn't export.", counts.dropped, what)

    def _flush_spans(self) -> None:
        self._provider.force_flush(convert_to_millis(self._flush_wait))
        self._provider.shutdown()

    def _flush_metrics(self) -> None:
        self._meters.shutdown(convert_to_millis(self._flush_wait))


def _flushing(flush: Callable[[], None], what: str) -> threading.Thread:
    thread = threading.Thread(target=flush, name=f"telemetry {what} flush", daemon=True)
    thread.start()
    return thread


def _context(parent: Span) -> Context:
    if isinstance(parent, OtelSpan):
        return trace.set_span_in_context(parent.otel, Context())
    return Context()


def _links(spans: Sequence[Span]) -> list[Link]:
    return [Link(span.otel.get_span_context()) for span in spans if isinstance(span, OtelSpan)]


class ExportCounts:
    """How many spans or log records were produced, and how many of them were exported; safe to
    count from several threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._produced = 0
        self._exported = 0

    def count_produced(self) -> None:
        with self._lock:
            self._produced += 1

    def count_exported(self, count: int) -> None:
        with self._lock:
            self._exported += count

    @property
    def dropped(self) -> int:
        with self._lock:
            return self._produced - self._exported


class _Ending(SpanProcessor):
    def __init__(self, counts: ExportCounts) -> None:
        self._counts = counts

    def on_end(self, span: ReadableSpan) -> None:
        self._counts.count_produced()


class _Counted(SpanExporter):
    def __init__(self, exporter: SpanExporter, counts: ExportCounts) -> None:
        self._exporter = exporter
        self._counts = counts

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        result = self._exporter.export(spans)
        if result is SpanExportResult.SUCCESS:
            self._counts.count_exported(len(spans))
        return result

    def shutdown(self) -> None:
        self._exporter.shutdown()


@dataclass(frozen=True)
class LogPipeline:
    """Where log records go: to ``exporter``, each text field cut past ``field_limit_bytes``, 0 for
    no limit, and each of ``secrets``, mapped to its kind, redacted."""

    exporter: LogRecordExporter
    field_limit_bytes: int = 128 * KILOBYTE
    secrets: Mapping[str, str] = field(default_factory=dict)


class OtelLogs:
    def __init__(
        self,
        provider: LoggerProvider,
        pipeline: LogPipeline,
        counts: ExportCounts,
        flush_wait: timedelta,
    ) -> None:
        self._provider = provider
        self._logger = provider.get_logger("orbit")
        self._pipeline = pipeline
        self._counts = counts
        self._flush_wait = flush_wait

    @property
    def counts(self) -> ExportCounts:
        return self._counts

    def prepare(
        self, name: str, body: object, attributes: Attributes, hidden: Mapping[str, str]
    ) -> PreparedRecord:
        pipeline = self._pipeline
        secrets = {**pipeline.secrets, **hidden}
        return prepare_record(name, body, attributes, pipeline.field_limit_bytes, secrets)

    def emit(self, record: PreparedRecord, severity: Severity, context: Context) -> None:
        self._counts.count_produced()
        self._logger.emit(
            context=context,
            severity_number=SEVERITIES[severity],
            severity_text=SEVERITIES[severity].name,
            event_name=record.name,
            body=record.body,
            attributes=record.attributes,
        )

    def flush(self) -> None:
        self._provider.force_flush(convert_to_millis(self._flush_wait))
        self._provider.shutdown()


class _CountedLogs(LogRecordExporter):
    def __init__(self, exporter: LogRecordExporter, counts: ExportCounts) -> None:
        self._exporter = exporter
        self._counts = counts

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        with skip_lines():
            result = self._exporter.export(batch)
        if result is LogRecordExportResult.SUCCESS:
            self._counts.count_exported(len(batch))
        return result

    def shutdown(self) -> None:
        self._exporter.shutdown()  # type: ignore[no-untyped-call]

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)


def _start_logs(pipeline: LogPipeline, resource: Resource, flush_wait: timedelta) -> OtelLogs:
    provider = LoggerProvider(resource=resource, shutdown_on_exit=False)
    counts = ExportCounts()
    provider.add_log_record_processor(
        BatchLogRecordProcessor(
            _CountedLogs(pipeline.exporter, counts),
            export_timeout_millis=convert_to_millis(flush_wait),
        )
    )
    return OtelLogs(provider, pipeline, counts, flush_wait)


def otel_telemetry(
    exporter: SpanExporter,
    reader: MetricReader,
    resource: Resource,
    flush_wait: timedelta = FLUSH_WAIT,
    logs: LogPipeline | None = None,
) -> OtelTelemetry:
    meters = MeterProvider(
        metric_readers=[reader],
        resource=resource,
        exemplar_filter=TraceBasedExemplarFilter(),
        shutdown_on_exit=False,
    )
    provider = TracerProvider(sampler=ALWAYS_ON, resource=resource, shutdown_on_exit=False)
    counts = ExportCounts()
    provider.add_span_processor(_Ending(counts))
    provider.add_span_processor(MetricsFromSpans(meters.get_meter("orbit")))
    provider.add_span_processor(BatchSpanProcessor(_Counted(exporter, counts)))
    records = _start_logs(logs, resource, flush_wait) if logs is not None else None
    return OtelTelemetry(provider, meters, counts, flush_wait, records)
