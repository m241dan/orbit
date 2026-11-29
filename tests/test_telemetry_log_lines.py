"""Orbit's own warning and error log lines, exported as log records."""

import json
import logging
from collections.abc import Sequence
from pathlib import Path

import pytest
from opentelemetry._logs import SeverityNumber
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from orbit.telemetry import TelemetryRun, TelemetrySettings, start_telemetry
from orbit.telemetry.log_lines import LogLines
from orbit.telemetry.otel import LogPipeline, otel_telemetry
from orbit.tracing import Attributes, Severity
from tests.telemetry_helpers import Traced
from tests.waiting import eventually_sync


def _line(traced: Traced) -> ReadableLogRecord:
    """The one ``orbit.log`` record ``traced`` exported."""
    [record] = traced.records("orbit.log")
    return record


def _body(record: ReadableLogRecord) -> dict[str, str]:
    """``record``'s body, parsed from its JSON."""
    body = record.log_record.body
    assert isinstance(body, str)
    parsed = json.loads(body)
    assert isinstance(parsed, dict)
    return parsed


def _line_handlers() -> list[logging.Handler]:
    """The handlers on orbit's logger that export its lines."""
    return [each for each in logging.getLogger("orbit").handlers if isinstance(each, LogLines)]


def test_a_warning_becomes_a_warn_record_with_its_message_and_logger() -> None:
    traced = Traced()

    logging.getLogger("orbit.agent.x").warning("merge failed: %s", "conflict")

    record = _line(traced)
    assert record.log_record.severity_number is SeverityNumber.WARN
    assert _body(record) == {"message": "merge failed: conflict"}
    assert dict(record.log_record.attributes or {}) == {"orbit.logger": "orbit.agent.x"}


def test_a_warning_inside_a_span_carries_its_trace_and_span_id() -> None:
    traced = Traced()
    with traced.telemetry.span("orbit.task") as span:
        logging.getLogger("orbit.agent.x").warning("merge failed")

    record = _line(traced).log_record
    context = span.otel.get_span_context()
    assert (record.trace_id, record.span_id) == (context.trace_id, context.span_id)


def test_a_logged_exception_becomes_an_error_record_with_its_traceback() -> None:
    traced = Traced()

    try:
        raise ValueError("bad merge")
    except ValueError:
        logging.getLogger("orbit.agent.x").exception("merge crashed")

    record = _line(traced)
    body = _body(record)
    assert record.log_record.severity_number is SeverityNumber.ERROR
    assert body["message"] == "merge crashed"
    assert "Traceback" in body["exception"]
    assert "ValueError: bad merge" in body["exception"]


@pytest.mark.parametrize("level", [logging.ERROR, logging.CRITICAL])
def test_errors_and_critical_lines_become_error_records(level: int) -> None:
    traced = Traced()

    logging.getLogger("orbit.y").log(level, "broken")

    assert _line(traced).log_record.severity_number is SeverityNumber.ERROR


def test_info_lines_and_opentelemetrys_warnings_become_no_records() -> None:
    traced = Traced()
    logging.getLogger("orbit").setLevel(logging.INFO)
    try:
        logging.getLogger("orbit.y").info("started")
    finally:
        logging.getLogger("orbit").setLevel(logging.NOTSET)
    logging.getLogger("opentelemetry.sdk").warning("export failed")

    assert traced.records("orbit.log") == []


def test_a_secret_in_a_warning_arrives_redacted() -> None:
    traced = Traced()

    logging.getLogger("orbit.y").warning("sent %s", "sk-ant-api03-x")

    assert _body(_line(traced)) == {"message": "sent [redacted:anthropic-key]"}


def test_closing_detaches_the_handler_from_orbits_logger() -> None:
    traced = Traced()
    assert len(_line_handlers()) == 1

    traced.close()

    assert _line_handlers() == []


def test_without_a_log_pipeline_no_handler_is_attached(tmp_path: Path) -> None:
    run = TelemetryRun("orbit-serve", tmp_path / "config", tmp_path / "state", {})
    telemetry = start_telemetry(TelemetrySettings(exporter="file", content_logs=False), run)

    assert _line_handlers() == []
    telemetry.close()


def test_the_file_exporter_writes_a_warning_as_an_orbit_log_record(tmp_path: Path) -> None:
    run = TelemetryRun("orbit-serve", tmp_path / "config", tmp_path / "state", {})
    telemetry = start_telemetry(TelemetrySettings(exporter="file"), run)
    logging.getLogger("orbit.agent.x").warning("merge failed: %s", "conflict")
    telemetry.close()

    [path] = (tmp_path / "state" / "telemetry").glob("logs-*.jsonl")
    [record] = json.loads(path.read_text())["resourceLogs"][0]["scopeLogs"][0]["logRecords"]
    assert record["eventName"] == "orbit.log"
    assert json.loads(record["body"]["stringValue"]) == {"message": "merge failed: conflict"}


class _Logging(LogRecordExporter):
    """Exports nothing, logging a warning on orbit's logger each time it's asked to."""

    def __init__(self) -> None:
        self.batches: list[int] = []

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        logging.getLogger("orbit.telemetry.x").warning("couldn't export")
        self.batches.append(len(batch))
        return LogRecordExportResult.FAILURE

    def shutdown(self) -> None:
        pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def test_the_warnings_a_failing_export_logs_are_not_exported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A short schedule delay lets the batch worker export while the handler is still attached,
    # as it does in a long-running orbit serve.
    monkeypatch.setenv("OTEL_BLRP_SCHEDULE_DELAY", "10")
    exporter = _Logging()
    telemetry = otel_telemetry(
        InMemorySpanExporter(),
        InMemoryMetricReader(),
        Resource.create({"service.name": "orbit-tests"}),
        logs=LogPipeline(exporter),
    )
    logging.getLogger("orbit.y").warning("first")
    eventually_sync(lambda: exporter.batches)
    telemetry.close()

    assert exporter.batches == [1]


def test_a_line_logged_while_a_line_is_recorded_makes_no_second_record() -> None:
    recorded: list[str] = []

    def record(name: str, body: object, attributes: Attributes, severity: Severity) -> None:
        recorded.append(name)
        logging.getLogger("orbit.y").warning("recording")

    lines = LogLines(record)
    lines.attach()
    logging.getLogger("orbit.y").warning("first")
    lines.detach()

    assert recorded == ["orbit.log"]


def test_a_failure_to_record_a_line_is_reported_not_raised(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def record(name: str, body: object, attributes: Attributes, severity: Severity) -> None:
        raise RuntimeError("no pipeline")

    monkeypatch.setattr(logging, "raiseExceptions", True)
    lines = LogLines(record)
    lines.attach()
    logging.getLogger("orbit.y").warning("first")
    lines.detach()

    assert "RuntimeError: no pipeline" in capsys.readouterr().err
