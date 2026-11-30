"""Counting what telemetry produced and exported, and warning of what it dropped on closing."""

import logging
import threading
from collections.abc import Sequence

import pytest
from opentelemetry._logs import LogRecord
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from orbit.telemetry.otel import (
    ExportCounts,
    LogPipeline,
    _Counted,
    _CountedLogs,
    otel_telemetry,
)

RESOURCE = Resource.create({"service.name": "orbit-tests"})


def _log_record() -> ReadableLogRecord:
    """A log record with nothing in it."""
    return ReadableLogRecord(LogRecord(), RESOURCE)


class FailingSpans(SpanExporter):
    """A span exporter that can't export."""

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return SpanExportResult.FAILURE


class FailingLogs(LogRecordExporter):
    """A log exporter that can't export."""

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return LogRecordExportResult.FAILURE

    def shutdown(self) -> None:
        """Nothing to shut down."""

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


class SucceedingLogs(FailingLogs):
    """A log exporter whose every export succeeds."""

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return LogRecordExportResult.SUCCESS


def test_dropped_is_what_was_produced_less_what_was_exported() -> None:
    counts = ExportCounts()
    for _ in range(5):
        counts.count_produced()

    counts.count_exported(3)

    assert counts.dropped == 2


def test_nothing_produced_drops_nothing() -> None:
    assert ExportCounts().dropped == 0


def test_a_failed_span_export_counts_nothing_exported() -> None:
    counts = ExportCounts()
    counts.count_produced()

    _Counted(FailingSpans(), counts).export([ReadableSpan(name="orbit.task")])

    assert counts.dropped == 1


def test_a_successful_span_export_counts_every_span_in_it() -> None:
    counts = ExportCounts()
    counts.count_produced()
    counts.count_produced()

    _Counted(InMemorySpanExporter(), counts).export(
        [ReadableSpan(name="orbit.task"), ReadableSpan(name="orbit.turn")]
    )

    assert counts.dropped == 0


def test_a_failed_log_export_counts_nothing_exported() -> None:
    counts = ExportCounts()
    counts.count_produced()

    _CountedLogs(FailingLogs(), counts).export([_log_record()])

    assert counts.dropped == 1


def test_a_successful_log_export_counts_every_record_in_it() -> None:
    counts = ExportCounts()
    counts.count_produced()
    counts.count_produced()

    _CountedLogs(SucceedingLogs(), counts).export([_log_record(), _log_record()])

    assert counts.dropped == 0


def test_productions_counted_from_several_threads_add_up() -> None:
    counts = ExportCounts()
    start = threading.Barrier(8)

    def produce() -> None:
        start.wait(5)
        for _ in range(1000):
            counts.count_produced()

    threads = [threading.Thread(target=produce) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert counts.dropped == 8000


def test_closing_warns_once_for_each_signal_that_dropped_some(
    caplog: pytest.LogCaptureFixture,
) -> None:
    telemetry = otel_telemetry(
        FailingSpans(), InMemoryMetricReader(), RESOURCE, logs=LogPipeline(FailingLogs())
    )
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {})
        telemetry.record("orbit.event", {})

    with caplog.at_level(logging.WARNING):
        telemetry.close()

    assert [record.getMessage() for record in caplog.records] == [
        "Telemetry dropped 1 spans it couldn't export.",
        "Telemetry dropped 2 log records it couldn't export.",
    ]


def test_closing_with_nothing_dropped_warns_of_nothing(caplog: pytest.LogCaptureFixture) -> None:
    telemetry = otel_telemetry(
        InMemorySpanExporter(),
        InMemoryMetricReader(),
        RESOURCE,
        logs=LogPipeline(SucceedingLogs()),
    )
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {})

    with caplog.at_level(logging.WARNING):
        telemetry.close()

    assert caplog.records == []
