"""The tracing port over the OpenTelemetry SDK: spans batched to an exporter, the current span
following orbit's own, the trace context carried in envelopes, metrics recorded from the spans,
live gauges, and log records batched to an exporter of their own."""

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field

from opentelemetry import trace
from opentelemetry._logs import SeverityNumber
from opentelemetry.context import Context
from opentelemetry.sdk._logs import LoggerProvider, ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    BatchLogRecordProcessor,
    LogRecordExporter,
    LogRecordExportResult,
)
from opentelemetry.sdk.metrics import AlwaysOffExemplarFilter, MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import Link, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from orbit.protocol import trace_carrier, with_trace_carrier
from orbit.telemetry.gauges import OtelGauges
from orbit.telemetry.metrics import MetricsFromSpans
from orbit.telemetry.run import FLUSH_SECONDS
from orbit.tracing import (
    Attributes,
    AttributeValue,
    Carrier,
    Severity,
    Span,
    current_span,
    prepare_body,
    span_block,
    use_span,
)

logger = logging.getLogger(__name__)

_PROPAGATOR = TraceContextTextMapPropagator()

KILOBYTE = 1024

LARGEST_RECORD = 1024 * KILOBYTE
"""The most bytes a log record's body and attributes may take serialized; a larger record is
replaced by an ``orbit.log.oversize`` one."""

OVERSIZE = "orbit.log.oversize"
"""The name of the record sent in place of one too large to send."""

_SEVERITIES: dict[Severity, SeverityNumber] = {
    "info": SeverityNumber.INFO,
    "warn": SeverityNumber.WARN,
    "error": SeverityNumber.ERROR,
}


class OtelSpan:
    """A span of the port over the OpenTelemetry span ``otel``."""

    def __init__(self, otel: trace.Span) -> None:
        self.otel = otel

    def set(self, **attributes: AttributeValue) -> None:
        """Set ``attributes`` on the span."""
        self.otel.set_attributes(attributes)

    def set_attributes(self, attributes: Attributes) -> None:
        """Set ``attributes`` on the span."""
        self.otel.set_attributes(attributes)

    def event(self, name: str, attributes: Attributes | None = None) -> None:
        """Record that ``name`` happened now, with ``attributes``."""
        self.otel.add_event(name, attributes)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        """Mark the span failed with ``message``, recording ``exception`` as an event."""
        self.otel.set_status(Status(StatusCode.ERROR, message))
        if exception is not None:
            self.otel.record_exception(exception)

    def end(self) -> None:
        """End the span now."""
        self.otel.end()

    def use(self) -> AbstractContextManager[Span]:
        """Make the span the current one for a block, without ending it."""
        return use_span(self)


class OtelTelemetry:
    """Telemetry over ``provider``, whose spans nest under orbit's current span, and ``meters``,
    which exports the metrics recorded from them and the :attr:`gauges` registered; ``counts``
    tells how many spans it couldn't export, and :meth:`close` waits at most ``flush_seconds``
    for the spans, metrics and log records not yet exported. Log records go to ``logs``; with
    none, :meth:`record` records nothing."""

    def __init__(
        self,
        provider: TracerProvider,
        meters: MeterProvider,
        counts: SpanCounts,
        flush_seconds: float = FLUSH_SECONDS,
        logs: OtelLogs | None = None,
    ) -> None:
        self._provider = provider
        self._meters = meters
        self._tracer = provider.get_tracer("orbit")
        self._gauges = OtelGauges(meters.get_meter("orbit"))
        self._counts = counts
        self._flush_seconds = flush_seconds
        self._logs = logs

    @property
    def gauges(self) -> OtelGauges:
        """What the live gauges are registered with, exported with the metrics."""
        return self._gauges

    def span(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> AbstractContextManager[OtelSpan]:
        """A span called ``name``, linked to each of ``links``, current for the block and ended
        on leaving it."""
        return span_block(self.start(name, attributes, links))

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> OtelSpan:
        """A span called ``name``, a child of the current span and linked to each of ``links``,
        running until its ``end``."""
        otel = self._tracer.start_span(
            name, context=_context(current_span()), attributes=attributes, links=_links(links)
        )
        return OtelSpan(otel)

    def carry[E: Carrier](self, envelope: E) -> E:
        """``envelope`` carrying the current span's trace context."""
        carrier: dict[str, str] = {}
        _PROPAGATOR.inject(carrier, context=_context(current_span()))
        return with_trace_carrier(envelope, carrier)

    def carried(self, envelope: Carrier) -> OtelSpan:
        """The remote span whose trace context ``envelope`` carries, to make current so the
        spans started under it are its children, or to link to; one recording nothing if it
        carries none."""
        context = _PROPAGATOR.extract(trace_carrier(envelope))
        return OtelSpan(trace.get_current_span(context))

    def record(
        self,
        name: str,
        body: object,
        attributes: Attributes | None = None,
        severity: Severity = "info",
        parent: Span | None = None,
    ) -> None:
        """Emit one log record called ``name`` whose body is ``body`` as JSON, redacted and cut,
        with ``attributes``, at ``severity``, carrying the trace context of ``parent``, or of
        orbit's current span; nothing without a log pipeline."""
        if self._logs is None:
            return
        context = _context(current_span() if parent is None else parent)
        self._logs.emit(name, body, attributes or {}, severity, context)

    def close(self) -> None:
        """Export the spans, metrics and log records not yet exported, side by side, waiting at
        most the flush time for all, then shut down, warning of the spans and log records that
        couldn't be exported."""
        deadline = time.monotonic() + self._flush_seconds
        flushes = [
            _flushing(self._flush_spans, "spans"),
            _flushing(self._flush_metrics, "metrics"),
            *([_flushing(self._logs.flush, "logs")] if self._logs is not None else []),
        ]
        for flushing in flushes:
            flushing.join(max(deadline - time.monotonic(), 0))
        dropped = self._counts.dropped
        if dropped:
            logger.warning("Telemetry dropped %d spans it couldn't export.", dropped)
        if self._logs is not None and self._logs.dropped:
            logger.warning(
                "Telemetry dropped %d log records it couldn't export.", self._logs.dropped
            )

    def _flush_spans(self) -> None:
        self._provider.force_flush(int(self._flush_seconds * 1000))
        self._provider.shutdown()

    def _flush_metrics(self) -> None:
        """Shut the meters down, which exports the metrics not yet exported first."""
        self._meters.shutdown(self._flush_seconds * 1000)


def _flushing(flush: Callable[[], None], what: str) -> threading.Thread:
    """A thread started running ``flush``, which flushes ``what``; it won't keep orbit from
    exiting."""
    thread = threading.Thread(target=flush, name=f"telemetry {what} flush", daemon=True)
    thread.start()
    return thread


def _context(parent: Span) -> Context:
    """The OpenTelemetry context whose span is ``parent``, if it's one of OpenTelemetry's; an
    empty one otherwise, so a span started in it starts a trace."""
    if isinstance(parent, OtelSpan):
        return trace.set_span_in_context(parent.otel, Context())
    return Context()


def _links(spans: Sequence[Span]) -> list[Link]:
    """Links to those of ``spans`` that are OpenTelemetry's: the others record nothing to link
    to."""
    return [Link(span.otel.get_span_context()) for span in spans if isinstance(span, OtelSpan)]


class SpanCounts:
    """How many spans ended, and how many of them were exported."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ended = 0
        self._exported = 0

    def ended(self) -> None:
        with self._lock:
            self._ended += 1

    def exported(self, count: int) -> None:
        with self._lock:
            self._exported += count

    @property
    def dropped(self) -> int:
        """How many spans ended but weren't exported."""
        with self._lock:
            return self._ended - self._exported


class _Ending(SpanProcessor):
    """Counts the spans that end in ``counts``."""

    def __init__(self, counts: SpanCounts) -> None:
        self._counts = counts

    def on_end(self, span: ReadableSpan) -> None:
        self._counts.ended()


class _Counted(SpanExporter):
    """``exporter``, counting the spans it exports in ``counts``."""

    def __init__(self, exporter: SpanExporter, counts: SpanCounts) -> None:
        self._exporter = exporter
        self._counts = counts

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        result = self._exporter.export(spans)
        if result is SpanExportResult.SUCCESS:
            self._counts.exported(len(spans))
        return result

    def shutdown(self) -> None:
        self._exporter.shutdown()


@dataclass(frozen=True)
class LogPipeline:
    """Where log records go: to ``exporter``, each text field in them cut past
    ``field_limit_bytes`` (0 for no limit), and each of ``secrets`` in them, mapped to its kind,
    redacted."""

    exporter: LogRecordExporter
    field_limit_bytes: int = 128 * KILOBYTE
    secrets: Mapping[str, str] = field(default_factory=dict)


class OtelLogs:
    """Log records emitted through ``provider``, prepared as ``pipeline`` says, with ``counts``
    telling how many weren't exported; :meth:`flush` waits at most ``flush_seconds``."""

    def __init__(
        self,
        provider: LoggerProvider,
        pipeline: LogPipeline,
        counts: RecordCounts,
        flush_seconds: float,
    ) -> None:
        self._provider = provider
        self._logger = provider.get_logger("orbit")
        self._pipeline = pipeline
        self._counts = counts
        self._flush_seconds = flush_seconds

    @property
    def dropped(self) -> int:
        """How many records were emitted but not exported."""
        return self._counts.dropped

    def emit(
        self,
        name: str,
        body: object,
        attributes: Attributes,
        severity: Severity,
        context: Context,
    ) -> None:
        """Emit the record called ``name`` with ``body`` as redacted and cut JSON, and
        ``attributes``, at ``severity`` in ``context``; in its place, an ``orbit.log.oversize``
        record if it's too large to send."""
        pipeline = self._pipeline
        prepared = prepare_body(body, pipeline.field_limit_bytes, pipeline.secrets, "log_field_kb")
        text = json.dumps(prepared, ensure_ascii=False)
        size = len(text.encode()) + len(json.dumps(dict(attributes)).encode())
        oversize = {**attributes, "orbit.log.name": name, "orbit.log.size": size}
        record = (name, text, attributes) if size <= LARGEST_RECORD else (OVERSIZE, "", oversize)
        self._counts.count_emitted()
        self._logger.emit(
            context=context,
            severity_number=_SEVERITIES[severity],
            severity_text=_SEVERITIES[severity].name,
            event_name=record[0],
            body=record[1],
            attributes=record[2],
        )

    def flush(self) -> None:
        """Export the records not yet exported, then shut down."""
        self._provider.force_flush(int(self._flush_seconds * 1000))
        self._provider.shutdown()


class RecordCounts:
    """How many log records were emitted, and how many of them were exported."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._emitted = 0
        self._exported = 0

    def count_emitted(self) -> None:
        """Count one record emitted."""
        with self._lock:
            self._emitted += 1

    def count_exported(self, count: int) -> None:
        """Count ``count`` records exported."""
        with self._lock:
            self._exported += count

    @property
    def dropped(self) -> int:
        """How many records were emitted but weren't exported."""
        with self._lock:
            return self._emitted - self._exported


class _CountedLogs(LogRecordExporter):
    """``exporter``, counting the records it exports in ``counts``."""

    def __init__(self, exporter: LogRecordExporter, counts: RecordCounts) -> None:
        self._exporter = exporter
        self._counts = counts

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        result = self._exporter.export(batch)
        if result is LogRecordExportResult.SUCCESS:
            self._counts.count_exported(len(batch))
        return result

    def shutdown(self) -> None:
        self._exporter.shutdown()  # type: ignore[no-untyped-call]

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)


def _start_logs(pipeline: LogPipeline, resource: Resource, flush_seconds: float) -> OtelLogs:
    """Log records describing ``resource``, batched to ``pipeline``'s exporter."""
    provider = LoggerProvider(resource=resource, shutdown_on_exit=False)
    counts = RecordCounts()
    provider.add_log_record_processor(
        BatchLogRecordProcessor(
            _CountedLogs(pipeline.exporter, counts), export_timeout_millis=flush_seconds * 1000
        )
    )
    return OtelLogs(provider, pipeline, counts, flush_seconds)


def otel_telemetry(
    exporter: SpanExporter,
    reader: MetricReader,
    resource: Resource,
    flush_seconds: float = FLUSH_SECONDS,
    logs: LogPipeline | None = None,
) -> OtelTelemetry:
    """Telemetry describing ``resource``, every span batched to ``exporter``, with no sampling,
    the metrics recorded from them read by ``reader``, and log records batched to ``logs``, if
    given."""
    # Orbit keeps its own current span, not OpenTelemetry's, so exemplars would name no span.
    meters = MeterProvider(
        metric_readers=[reader],
        resource=resource,
        exemplar_filter=AlwaysOffExemplarFilter(),
        shutdown_on_exit=False,
    )
    provider = TracerProvider(sampler=ALWAYS_ON, resource=resource, shutdown_on_exit=False)
    counts = SpanCounts()
    provider.add_span_processor(_Ending(counts))
    provider.add_span_processor(MetricsFromSpans(meters.get_meter("orbit")))
    provider.add_span_processor(BatchSpanProcessor(_Counted(exporter, counts)))
    records = _start_logs(logs, resource, flush_seconds) if logs is not None else None
    return OtelTelemetry(provider, meters, counts, flush_seconds, records)
