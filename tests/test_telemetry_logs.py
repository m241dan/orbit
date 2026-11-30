"""Log records made through the port, exported by the OpenTelemetry SDK."""

import json
import logging
from collections.abc import Sequence

import pytest
from opentelemetry._logs import SeverityNumber
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    InMemoryLogRecordExporter,
    LogRecordExporter,
    LogRecordExportResult,
)
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from orbit.telemetry.otel import ExportCounts, LogPipeline, _CountedLogs, otel_telemetry
from orbit.tracing import NoSpan, NoTelemetry, Severity, use_span
from tests.telemetry_helpers import Traced

KB = 1024


def _record(traced: Traced, name: str = "orbit.event") -> ReadableLogRecord:
    """The one record called ``name`` ``traced`` exported."""
    [record] = traced.records(name)
    return record


def _body(record: ReadableLogRecord) -> object:
    """``record``'s body, parsed from its JSON."""
    body = record.log_record.body
    assert isinstance(body, str)
    return json.loads(body)


def test_a_record_is_named_with_its_body_as_json_its_attributes_and_info_severity() -> None:
    traced = Traced()

    traced.telemetry.record("orbit.event", {"text": "hi"}, {"orbit.seq": 3})

    record = _record(traced).log_record
    assert record.event_name == "orbit.event"
    assert record.body == '{"text": "hi"}'
    assert dict(record.attributes or {}) == {"orbit.seq": 3}
    assert record.severity_number is SeverityNumber.INFO
    assert record.severity_text == "INFO"


def test_a_record_with_a_bytes_value_exports_a_marker_in_its_place() -> None:
    traced = Traced()

    traced.telemetry.record("orbit.event", {"b": b"\x00", "text": "hi", "n": 3})

    assert _body(_record(traced)) == {"b": "[unserialisable: bytes]", "text": "hi", "n": 3}


def test_a_record_with_a_tuple_key_exports_a_marker_key_in_its_place() -> None:
    traced = Traced()

    traced.telemetry.record("orbit.event", {("a", 1): "x", "text": "hi"})

    assert _body(_record(traced)) == {"[unserialisable: tuple]": "x", "text": "hi"}


def test_a_record_with_two_tuple_keys_exports_both_values() -> None:
    traced = Traced()

    traced.telemetry.record("orbit.event", {("a", 1): "x", ("b", 2): "y"})

    assert _body(_record(traced)) == {
        "[unserialisable: tuple]": "x",
        "[unserialisable: tuple #2]": "y",
    }


def test_a_record_with_a_known_secret_in_bytes_exports_no_trace_of_it() -> None:
    secret = "s3cr3t-'value'"
    traced = Traced(secrets={secret: "otlp-header"})

    traced.telemetry.record("orbit.event", {"b": secret.encode()})

    body = _record(traced).log_record.body
    assert isinstance(body, str)
    assert "s3cr3t" not in body
    assert json.loads(body) == {"b": "[unserialisable: bytes]"}


@pytest.mark.parametrize(
    ("severity", "number"), [("warn", SeverityNumber.WARN), ("error", SeverityNumber.ERROR)]
)
def test_a_records_severity_maps_to_the_sdks(severity: Severity, number: SeverityNumber) -> None:
    traced = Traced()

    traced.telemetry.record("orbit.event", {}, severity=severity)

    record = _record(traced).log_record
    assert record.severity_number is number
    assert record.severity_text == number.name


def test_a_record_made_inside_a_span_carries_its_trace_and_span_id() -> None:
    traced = Traced()
    with traced.telemetry.span("orbit.task") as span:
        traced.telemetry.record("orbit.event", {})

    record = _record(traced).log_record
    context = span.otel.get_span_context()
    assert (record.trace_id, record.span_id) == (context.trace_id, context.span_id)


def test_a_record_given_a_parent_carries_the_parents_ids_over_the_current_spans() -> None:
    traced = Traced()
    parent = traced.telemetry.start("orbit.agent.process")
    with traced.telemetry.span("orbit.task"):
        traced.telemetry.record("orbit.event", {}, parent=parent)
    parent.end()

    record = _record(traced).log_record
    context = parent.otel.get_span_context()
    assert (record.trace_id, record.span_id) == (context.trace_id, context.span_id)


def test_a_record_outside_opentelemetrys_spans_carries_no_trace() -> None:
    traced = Traced()
    traced.telemetry.record("orbit.event", {})
    with use_span(NoSpan("orbit.task")):
        traced.telemetry.record("orbit.event", {})

    assert [record.log_record.trace_id for record in traced.records("orbit.event")] == [0, 0]


def test_a_long_text_field_is_cut_to_log_field_kb_around_a_marker() -> None:
    traced = Traced()

    traced.telemetry.record("orbit.event", {"output": "x" * 300 * KB})

    body = _body(_record(traced))
    assert isinstance(body, dict)
    head, marker, tail = body["output"].split("\n")
    assert len(head) + len(tail) == 128 * KB
    assert marker == "… 172 KB cut by orbit's log_field_kb …"


def test_with_log_field_kb_zero_a_long_text_field_arrives_whole() -> None:
    traced = Traced(log_field_kb=0)

    traced.telemetry.record("orbit.event", {"output": "x" * 300 * KB})

    assert _body(_record(traced)) == {"output": "x" * 300 * KB}


def test_known_secrets_and_secret_patterns_are_redacted_in_the_body() -> None:
    traced = Traced(secrets={"collector-key-123": "otlp-header"})

    traced.telemetry.record("orbit.event", ["key collector-key-123", "sk-ant-api03-abc"])

    assert _body(_record(traced)) == [
        "key [redacted:otlp-header]",
        "[redacted:anthropic-key]",
    ]


def test_a_hidden_value_is_redacted_as_its_kind_beside_the_known_secrets() -> None:
    traced = Traced(secrets={"collector-key-123": "otlp-header"})
    traced.telemetry.hide("token-abc-123", "orbit-token")

    traced.telemetry.record("orbit.event", ["key collector-key-123", "token token-abc-123"])

    assert _body(_record(traced)) == [
        "key [redacted:otlp-header]",
        "token [redacted:orbit-token]",
    ]


def test_a_forgotten_value_is_no_longer_redacted_or_held() -> None:
    traced = Traced()
    traced.telemetry.hide("token-abc-123", "orbit-token")
    traced.telemetry.forget("token-abc-123")

    traced.telemetry.record("orbit.event", "token token-abc-123")

    assert _body(_record(traced)) == "token token-abc-123"
    assert traced.telemetry.hidden == {}


def test_forgetting_a_value_never_hidden_changes_nothing() -> None:
    traced = Traced()
    traced.telemetry.hide("token-abc-123", "orbit-token")

    traced.telemetry.forget("token-xyz-789")
    traced.close()

    assert traced.telemetry.hidden == {"token-abc-123": "orbit-token"}


def test_a_record_still_over_a_megabyte_arrives_as_an_oversize_record() -> None:
    traced = Traced(log_field_kb=0)
    body = {f"field{index}": "x" * 300 * KB for index in range(4)}

    traced.telemetry.record("orbit.event", body, {"orbit.seq": 3}, severity="warn")

    assert traced.records("orbit.event") == []
    record = _record(traced, "orbit.log.oversize").log_record
    attributes = dict(record.attributes or {})
    size = attributes.pop("orbit.log.size")
    assert attributes == {"orbit.seq": 3, "orbit.log.name": "orbit.event"}
    assert isinstance(size, int)
    assert size > 1200 * KB
    assert record.body == ""
    assert record.severity_number is SeverityNumber.WARN


def test_a_record_of_exactly_a_megabyte_is_sent_whole() -> None:
    traced = Traced(log_field_kb=0)
    # The body's ``{"a": ""}`` and the attributes' ``{}`` take 11 bytes.
    body = {"a": "x" * (1024 * KB - 11)}

    traced.telemetry.record("orbit.event", body)

    assert _body(_record(traced)) == body


class FailingLogs(LogRecordExporter):
    """A log exporter that can't export."""

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return LogRecordExportResult.FAILURE

    def shutdown(self) -> None:
        """Nothing to shut down."""

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def _resource() -> Resource:
    return Resource.create({"service.name": "orbit-tests"})


def test_closing_warns_naming_the_log_records_that_couldnt_be_exported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    spans = InMemorySpanExporter()
    telemetry = otel_telemetry(
        spans, InMemoryMetricReader(), _resource(), logs=LogPipeline(FailingLogs())
    )
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {})
        telemetry.record("orbit.event", {})

    with caplog.at_level(logging.WARNING):
        telemetry.close()

    assert [record.getMessage() for record in caplog.records] == [
        "Telemetry dropped 2 log records it couldn't export."
    ]
    assert [span.name for span in spans.get_finished_spans()] == ["orbit.task"]


def test_closing_after_every_record_is_exported_warns_of_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    traced = Traced()
    traced.telemetry.record("orbit.event", {})

    with caplog.at_level(logging.WARNING):
        assert len(traced.records("orbit.event")) == 1

    assert caplog.records == []


def test_without_a_log_pipeline_a_record_records_nothing() -> None:
    spans = InMemorySpanExporter()
    telemetry = otel_telemetry(spans, InMemoryMetricReader(), _resource())
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {"text": "hi"})

    telemetry.close()

    assert [span.name for span in spans.get_finished_spans()] == ["orbit.task"]


def test_no_telemetry_records_nothing() -> None:
    NoTelemetry().record("orbit.event", {"text": "hi"}, {"orbit.seq": 3}, "error", NoSpan("x"))


def test_no_telemetry_hides_and_forgets_nothing() -> None:
    telemetry = NoTelemetry()

    telemetry.hide("token-abc-123", "orbit-token")
    telemetry.forget("token-abc-123")


def test_flushing_the_counted_exporter_flushes_the_one_it_counts_for() -> None:
    exporter = InMemoryLogRecordExporter()  # type: ignore[no-untyped-call]

    assert _CountedLogs(exporter, ExportCounts()).force_flush(10)
