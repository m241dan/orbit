import json
import logging
import socket
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any, ClassVar

import pytest
from google.protobuf.json_format import Parse
from opentelemetry._logs import LogRecord
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    InMemoryMetricReader,
    MetricExporter,
    MetricExportResult,
    MetricsData,
)
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import Link, set_span_in_context

from orbit import __version__
from orbit.telemetry import (
    FLUSH_WAIT,
    HeadersFileError,
    Off,
    TelemetryNotInstalled,
    TelemetryRun,
    TelemetrySettings,
    start_telemetry,
)
from orbit.telemetry.file_exporter import (
    OtlpJsonFileExporter,
    OtlpJsonLogsFileExporter,
    OtlpJsonMetricsFileExporter,
    Rotation,
    encode_otlp_logs,
    encode_otlp_metrics,
    encode_otlp_spans,
)
from orbit.telemetry.otel import KILOBYTE, OtelTelemetry
from orbit.tracing import NoGauges
from tests.telemetry_helpers import Traced
from tests.waiting import eventually_sync


def _run(tmp_path: Path, environ: dict[str, str] | None = None) -> TelemetryRun:
    return TelemetryRun("orbit-serve", tmp_path / "config", tmp_path / "state", environ or {})


def test_orbit_waits_five_seconds_at_most_for_spans_on_exit() -> None:
    assert timedelta(seconds=5) == FLUSH_WAIT


def test_with_no_exporter_telemetry_is_off_and_closes_doing_nothing(tmp_path: Path) -> None:
    telemetry = start_telemetry(TelemetrySettings(), _run(tmp_path))

    assert isinstance(telemetry, Off)
    assert isinstance(telemetry.gauges, NoGauges)
    with telemetry.span("orbit.task"):
        pass
    telemetry.close()


def test_with_no_exporter_the_sdk_is_never_imported(tmp_path: Path) -> None:
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "import orbit.cli\n"
        "from orbit.telemetry import TelemetryRun, TelemetrySettings, start_telemetry\n"
        "run = TelemetryRun('orbit-chat', Path('.'), Path('.'), {})\n"
        "start_telemetry(TelemetrySettings(), run).close()\n"
        "print(sorted(m for m in sys.modules if m.startswith(('opentelemetry.sdk', 'orbit.'))))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True, cwd=tmp_path
    )

    assert "opentelemetry.sdk" not in result.stdout
    assert "orbit.telemetry.otel" not in result.stdout


@pytest.mark.parametrize(
    ("table", "extra"),
    [
        ({"exporter": "otlp"}, "telemetry"),
        ({"exporter": "otlp", "protocol": "grpc"}, "telemetry-grpc"),
        ({"exporter": "file"}, "telemetry"),
    ],
)
def test_telemetry_configured_without_its_extra_names_the_extra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: dict[str, str], extra: str
) -> None:
    monkeypatch.setitem(sys.modules, "orbit.telemetry.exporters", None)
    settings = TelemetrySettings.model_validate(table)

    with pytest.raises(TelemetryNotInstalled) as raised:
        start_telemetry(settings, _run(tmp_path))
    assert str(raised.value) == (
        f"Telemetry is configured but not installed: pip install 'orbit[{extra}]'"
    )


def _lines(directory: Path) -> list[dict[str, Any]]:
    files = sorted(directory.glob("spans-*.jsonl"))
    return [json.loads(line) for path in files for line in path.read_text().splitlines()]


def _attributes(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {item["key"]: next(iter(item["value"].values())) for item in items}


def test_the_file_exporter_writes_otlp_json_lines_with_the_resource(tmp_path: Path) -> None:
    telemetry = start_telemetry(TelemetrySettings(exporter="file"), _run(tmp_path))
    with telemetry.span("orbit.task", {"orbit.task.id": "t1"}), telemetry.span("orbit.task.run"):
        pass
    telemetry.close()

    [request] = _lines(tmp_path / "state" / "telemetry")
    [resource_spans] = request["resourceSpans"]
    resource = _attributes(resource_spans["resource"]["attributes"])
    assert resource["service.name"] == "orbit"
    assert resource["service.version"] == __version__
    assert resource["service.namespace"] == "orbit-serve"
    assert resource["host.name"] == socket.gethostname()
    assert len(resource["service.instance.id"]) == 36
    [scope] = resource_spans["scopeSpans"]
    spans = {span["name"]: span for span in scope["spans"]}
    task, run = spans["orbit.task"], spans["orbit.task.run"]
    assert _attributes(task["attributes"]) == {"orbit.task.id": "t1"}
    assert len(task["traceId"]) == 32 and len(task["spanId"]) == 16
    assert "parentSpanId" not in task
    assert run["parentSpanId"] == task["spanId"]
    assert run["traceId"] == task["traceId"]


def _metric_lines(directory: Path) -> list[str]:
    files = sorted(directory.glob("metrics-*.jsonl"))
    return [line for path in files for line in path.read_text().splitlines()]


def test_the_file_exporter_writes_metrics_lines_that_parse_as_otlp_metrics(
    tmp_path: Path,
) -> None:
    telemetry = start_telemetry(TelemetrySettings(exporter="file"), _run(tmp_path))
    with telemetry.span("orbit.task", {"orbit.role": "coder", "orbit.task.status": "completed"}):
        pass
    telemetry.close()

    [line] = _metric_lines(tmp_path / "state" / "telemetry")
    Parse(line, ExportMetricsServiceRequest())
    [resource_metrics] = json.loads(line)["resourceMetrics"]
    resource = _attributes(resource_metrics["resource"]["attributes"])
    assert resource["service.name"] == "orbit"
    assert resource["service.namespace"] == "orbit-serve"
    [scope] = resource_metrics["scopeMetrics"]
    assert scope["scope"]["name"] == "orbit"
    [metric] = scope["metrics"]
    assert (metric["name"], metric["unit"]) == ("orbit.tasks", "{task}")
    [point] = metric["sum"]["dataPoints"]
    assert point["asInt"] == "1"
    assert _attributes(point["attributes"]) == {
        "orbit.role": "coder",
        "orbit.task.status": "completed",
    }


def test_the_file_exporter_writes_metric_exemplar_ids_in_hex_naming_their_span(
    tmp_path: Path,
) -> None:
    telemetry = start_telemetry(TelemetrySettings(exporter="file"), _run(tmp_path))
    with telemetry.span("orbit.verify.step", {"orbit.verify.step.name": "Ruff lint"}):
        pass
    telemetry.close()

    directory = tmp_path / "state" / "telemetry"
    [line] = _metric_lines(directory)
    [metric] = json.loads(line)["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]
    [point] = metric["histogram"]["dataPoints"]
    [exemplar] = point["exemplars"]
    [request] = _lines(directory)
    [step] = request["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert (exemplar["traceId"], exemplar["spanId"]) == (step["traceId"], step["spanId"])


def test_metrics_are_exported_every_metrics_interval(tmp_path: Path) -> None:
    settings = TelemetrySettings.model_construct(exporter="file", metrics_interval_s=0.3)
    telemetry = start_telemetry(settings, _run(tmp_path))
    with telemetry.span("orbit.task"):
        pass

    directory = tmp_path / "state" / "telemetry"
    eventually_sync(lambda: _metric_lines(directory))
    exported = _metric_lines(directory)
    telemetry.close()

    assert len(exported) == 1


def test_each_start_is_a_new_instance_named_as_configured(tmp_path: Path) -> None:
    settings = TelemetrySettings(exporter="file", service_name="orbit-ci")
    for _ in range(2):
        telemetry = start_telemetry(settings, _run(tmp_path))
        with telemetry.span("orbit.task"):
            pass
        telemetry.close()

    resources = [
        _attributes(request["resourceSpans"][0]["resource"]["attributes"])
        for request in _lines(tmp_path / "state" / "telemetry")
    ]
    assert {resource["service.name"] for resource in resources} == {"orbit-ci"}
    assert len({resource["service.instance.id"] for resource in resources}) == 2


def test_encode_otlp_spans_writes_links_ids_in_hex() -> None:
    tracer = TracerProvider().get_tracer("tests")
    linked = tracer.start_span("orbit.review")
    span = tracer.start_span("orbit.task", links=[Link(linked.get_span_context())])
    span.end()
    assert isinstance(span, ReadableSpan)

    request = encode_otlp_spans([span])

    [link] = request["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["links"]
    assert link["spanId"] == f"{linked.get_span_context().span_id:016x}"
    assert link["traceId"] == f"{linked.get_span_context().trace_id:032x}"


def test_encode_otlp_spans_writes_a_spans_ids_in_hex_and_its_attributes_as_given() -> None:
    tracer = TracerProvider().get_tracer("tests")
    parent = tracer.start_span("orbit.task")
    linked = tracer.start_span("orbit.review")
    span = tracer.start_span(
        "orbit.verify",
        context=set_span_in_context(parent),
        links=[Link(linked.get_span_context())],
        attributes={"traceId": "user-value", "spanId": "x"},
    )
    span.end()
    assert isinstance(span, ReadableSpan)

    [written] = encode_otlp_spans([span])["resourceSpans"][0]["scopeSpans"][0]["spans"]

    context = span.get_span_context()
    [link] = written["links"]
    assert (written["traceId"], written["spanId"], written["parentSpanId"]) == (
        f"{context.trace_id:032x}",
        f"{context.span_id:016x}",
        f"{parent.get_span_context().span_id:016x}",
    )
    assert (link["traceId"], link["spanId"]) == (
        f"{linked.get_span_context().trace_id:032x}",
        f"{linked.get_span_context().span_id:016x}",
    )
    assert written["attributes"] == [
        {"key": "traceId", "value": {"stringValue": "user-value"}},
        {"key": "spanId", "value": {"stringValue": "x"}},
    ]


def test_encode_otlp_logs_leaves_nested_attributes_as_given() -> None:
    record = _logged("orbit.event")
    nested = ReadableLogRecord(
        LogRecord(
            trace_id=record.log_record.trace_id,
            span_id=record.log_record.span_id,
            attributes={"outer": {"traceId": "user-value"}},
        ),
        record.resource,
        record.instrumentation_scope,
    )

    [written] = encode_otlp_logs([nested])["resourceLogs"][0]["scopeLogs"][0]["logRecords"]

    assert written["traceId"] == f"{record.log_record.trace_id:032x}"
    assert written["attributes"] == [
        {
            "key": "outer",
            "value": {
                "kvlistValue": {
                    "values": [{"key": "traceId", "value": {"stringValue": "user-value"}}]
                }
            },
        }
    ]


class Ticking:
    """A clock a second later each time it's read."""

    def __init__(self) -> None:
        self.now = datetime(2026, 10, 22, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def _ended(name: str) -> ReadableSpan:
    span = TracerProvider().get_tracer("tests").start_span(name)
    span.end()
    assert isinstance(span, ReadableSpan)
    return span


def test_the_file_exporter_rotates_past_its_size_keeping_the_newest_files(tmp_path: Path) -> None:
    line = len(json.dumps(encode_otlp_spans([_ended("orbit.task")]), separators=(",", ":"))) + 1
    exporter = OtlpJsonFileExporter(tmp_path, Rotation(2 * line + 10, keep=2), Ticking())

    results = [exporter.export([_ended(f"span-{n}")]) for n in range(7)]

    assert set(results) == {SpanExportResult.SUCCESS}
    files = sorted(tmp_path.glob("spans-*.jsonl"))
    assert len(files) == 2
    names = [
        request["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"]
        for request in _lines(tmp_path)
    ]
    assert names == ["span-4", "span-5", "span-6"]
    assert [len(path.read_text().splitlines()) for path in files] == [2, 1]


def test_the_file_exporter_starts_a_new_file_if_its_file_is_removed(tmp_path: Path) -> None:
    exporter = OtlpJsonFileExporter(tmp_path, Rotation(1_000_000, 5), Ticking())
    exporter.export([_ended("first")])
    [first] = tmp_path.glob("spans-*.jsonl")
    first.unlink()

    exporter.export([_ended("second")])

    [request] = _lines(tmp_path)
    assert request["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"] == "second"


def test_the_span_files_are_readable_by_their_owner_alone(tmp_path: Path) -> None:
    exporter = OtlpJsonFileExporter(tmp_path / "telemetry", Rotation(1_000_000, 5))
    exporter.export([_ended("orbit.task")])

    [path] = (tmp_path / "telemetry").glob("spans-*.jsonl")
    assert path.stat().st_mode & 0o077 == 0
    assert (tmp_path / "telemetry").stat().st_mode & 0o077 == 0


def test_a_file_export_that_cant_be_written_fails(tmp_path: Path) -> None:
    blocked = tmp_path / "telemetry"
    blocked.write_text("a file, not a directory")
    exporter = OtlpJsonFileExporter(blocked, Rotation(1_000_000, 5))

    assert exporter.export([_ended("orbit.task")]) is SpanExportResult.FAILURE
    assert exporter.force_flush()
    exporter.shutdown()


def test_a_file_export_that_cant_be_written_logs_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "telemetry"
    blocked.write_text("a file, not a directory")
    exporter = OtlpJsonFileExporter(blocked, Rotation(1_000_000, 5))

    with caplog.at_level(logging.WARNING):
        result = exporter.export([_ended("orbit.task")])

    assert result is SpanExportResult.FAILURE
    [record] = caplog.records
    assert (record.name, record.levelno) == ("orbit.telemetry.file_exporter", logging.WARNING)
    assert record.getMessage().startswith(f"Telemetry couldn't write spans to {blocked}: ")


def _metrics(name: str) -> MetricsData:
    reader = InMemoryMetricReader()
    MeterProvider(metric_readers=[reader]).get_meter("tests").create_counter(name).add(1)
    data = reader.get_metrics_data()
    assert data is not None
    return data


def _metric_names(directory: Path) -> list[str]:
    return [
        json.loads(line)["resourceMetrics"][0]["scopeMetrics"][0]["metrics"][0]["name"]
        for line in _metric_lines(directory)
    ]


def test_the_metrics_file_exporter_rotates_past_its_size_keeping_the_newest_files(
    tmp_path: Path,
) -> None:
    line = len(json.dumps(encode_otlp_metrics(_metrics("m-0")), separators=(",", ":"))) + 1
    exporter = OtlpJsonMetricsFileExporter(tmp_path, Rotation(2 * line + 10, keep=2), Ticking())

    results = [exporter.export(_metrics(f"m-{n}")) for n in range(5)]

    assert set(results) == {MetricExportResult.SUCCESS}
    files = sorted(tmp_path.glob("metrics-*.jsonl"))
    assert [len(path.read_text().splitlines()) for path in files] == [2, 1]
    assert _metric_names(tmp_path) == ["m-2", "m-3", "m-4"]


def test_metrics_and_span_files_rotate_apart(tmp_path: Path) -> None:
    rotation = Rotation(1_000_000, keep=1)
    spans = OtlpJsonFileExporter(tmp_path, rotation, Ticking())
    metrics = OtlpJsonMetricsFileExporter(tmp_path, rotation, Ticking())

    spans.export([_ended("orbit.task")])
    metrics.export(_metrics("orbit.tasks"))

    assert len(list(tmp_path.glob("spans-*.jsonl"))) == 1
    assert _metric_names(tmp_path) == ["orbit.tasks"]


def test_the_metrics_files_are_readable_by_their_owner_alone(tmp_path: Path) -> None:
    exporter = OtlpJsonMetricsFileExporter(tmp_path / "telemetry", Rotation(1_000_000, 5))
    exporter.export(_metrics("orbit.tasks"))

    [path] = (tmp_path / "telemetry").glob("metrics-*.jsonl")
    assert path.stat().st_mode & 0o077 == 0
    assert (tmp_path / "telemetry").stat().st_mode & 0o077 == 0


def test_a_metrics_file_export_that_cant_be_written_fails_logging_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "telemetry"
    blocked.write_text("a file, not a directory")
    exporter = OtlpJsonMetricsFileExporter(blocked, Rotation(1_000_000, 5))

    with caplog.at_level(logging.WARNING):
        result = exporter.export(_metrics("orbit.tasks"))

    assert result is MetricExportResult.FAILURE
    [record] = caplog.records
    assert (record.name, record.levelno) == ("orbit.telemetry.file_exporter", logging.WARNING)
    assert record.getMessage().startswith(f"Telemetry couldn't write metrics to {blocked}: ")
    assert exporter.force_flush()
    exporter.shutdown()


def _log_lines(directory: Path) -> list[str]:
    files = sorted(directory.glob("logs-*.jsonl"))
    return [line for path in files for line in path.read_text().splitlines()]


def _logged(name: str) -> ReadableLogRecord:
    traced = Traced()
    with traced.telemetry.span("orbit.task"):
        traced.telemetry.record(name, {"text": "hi"})
    [record] = traced.records(name)
    return record


def _log_names(directory: Path) -> list[str]:
    return [
        json.loads(line)["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]["eventName"]
        for line in _log_lines(directory)
    ]


def test_the_file_exporter_writes_log_records_as_encode_otlp_logs_lines(
    tmp_path: Path,
) -> None:
    telemetry = start_telemetry(TelemetrySettings(exporter="file"), _run(tmp_path))
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {"text": "sent sk-ant-api03-x"})
    telemetry.close()

    directory = tmp_path / "state" / "telemetry"
    [line] = _log_lines(directory)
    Parse(line, ExportLogsServiceRequest())
    [resource_logs] = json.loads(line)["resourceLogs"]
    resource = _attributes(resource_logs["resource"]["attributes"])
    assert resource["service.namespace"] == "orbit-serve"
    [record] = resource_logs["scopeLogs"][0]["logRecords"]
    assert record["eventName"] == "orbit.event"
    assert json.loads(record["body"]["stringValue"]) == {"text": "sent [redacted:anthropic-key]"}
    [span] = _lines(directory)[0]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert (record["traceId"], record["spanId"]) == (span["traceId"], span["spanId"])
    [path] = directory.glob("logs-*.jsonl")
    assert path.stat().st_mode & 0o077 == 0


def test_the_file_exporter_cuts_a_log_records_text_field_past_log_field_kb(
    tmp_path: Path,
) -> None:
    telemetry = start_telemetry(TelemetrySettings(exporter="file", log_field_kb=1), _run(tmp_path))
    telemetry.record("orbit.event", {"output": "x" * 4 * KILOBYTE})
    telemetry.close()

    [line] = _log_lines(tmp_path / "state" / "telemetry")
    record = json.loads(line)["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
    head, marker, tail = json.loads(record["body"]["stringValue"])["output"].split("\n")
    assert (len(head), len(tail)) == (512, 512)
    assert marker == "… 3 KB cut by orbit's log_field_kb …"


def test_without_content_logs_the_file_exporter_writes_no_logs_file(tmp_path: Path) -> None:
    settings = TelemetrySettings(exporter="file", content_logs=False)
    telemetry = start_telemetry(settings, _run(tmp_path))
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {"text": "hi"})
    telemetry.close()

    directory = tmp_path / "state" / "telemetry"
    assert len(_lines(directory)) == 1
    assert list(directory.glob("logs-*.jsonl")) == []


def test_the_logs_file_exporter_rotates_past_its_size_keeping_the_newest_files(
    tmp_path: Path,
) -> None:
    line = len(json.dumps(encode_otlp_logs([_logged("log-0")]), separators=(",", ":"))) + 1
    exporter = OtlpJsonLogsFileExporter(tmp_path, Rotation(2 * line + 10, keep=2), Ticking())

    results = [exporter.export([_logged(f"log-{n}")]) for n in range(5)]

    assert set(results) == {LogRecordExportResult.SUCCESS}
    files = sorted(tmp_path.glob("logs-*.jsonl"))
    assert [len(path.read_text().splitlines()) for path in files] == [2, 1]
    assert _log_names(tmp_path) == ["log-2", "log-3", "log-4"]


def test_logs_and_span_files_rotate_apart(tmp_path: Path) -> None:
    rotation = Rotation(1_000_000, keep=1)
    spans = OtlpJsonFileExporter(tmp_path, rotation, Ticking())
    logs = OtlpJsonLogsFileExporter(tmp_path, rotation, Ticking())

    spans.export([_ended("orbit.task")])
    logs.export([_logged("orbit.event")])

    assert len(list(tmp_path.glob("spans-*.jsonl"))) == 1
    assert _log_names(tmp_path) == ["orbit.event"]


def test_encode_otlp_logs_writes_a_records_ids_in_hex() -> None:
    record = _logged("orbit.event")
    context = record.log_record

    [written] = encode_otlp_logs([record])["resourceLogs"][0]["scopeLogs"][0]["logRecords"]

    assert written["traceId"] == f"{context.trace_id:032x}"
    assert written["spanId"] == f"{context.span_id:016x}"


def test_a_logs_file_export_that_cant_be_written_fails_logging_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "telemetry"
    blocked.write_text("a file, not a directory")
    exporter = OtlpJsonLogsFileExporter(blocked, Rotation(1_000_000, 5))

    with caplog.at_level(logging.WARNING):
        result = exporter.export([_logged("orbit.event")])

    assert result is LogRecordExportResult.FAILURE
    [record] = caplog.records
    assert (record.name, record.levelno) == ("orbit.telemetry.file_exporter", logging.WARNING)
    assert record.getMessage().startswith(f"Telemetry couldn't write log records to {blocked}: ")
    assert exporter.force_flush()
    exporter.shutdown()


def test_the_console_exporter_writes_spans_and_metrics_to_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    telemetry = start_telemetry(TelemetrySettings(exporter="console"), _run(tmp_path))
    with telemetry.span("orbit.task"):
        pass
    telemetry.close()

    captured = capsys.readouterr()
    assert '"name": "orbit.task"' in captured.err
    assert '"name": "orbit.tasks"' in captured.err
    assert captured.out == ""


def test_the_console_exporter_writes_no_log_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    telemetry = start_telemetry(TelemetrySettings(exporter="console"), _run(tmp_path))
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {"text": "hi"})
    telemetry.close()

    captured = capsys.readouterr()
    assert '"name": "orbit.task"' in captured.err
    assert "orbit.event" not in captured.err


@dataclass
class Received:
    paths: list[str] = field(default_factory=list)
    authorization: list[str | None] = field(default_factory=list)
    spans: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    records: list[tuple[str, str]] = field(default_factory=list)

    def logs(self, body: bytes) -> None:
        request = ExportLogsServiceRequest.FromString(body)
        for resource in request.resource_logs:
            for scope in resource.scope_logs:
                self.records += [
                    (record.event_name, record.body.string_value) for record in scope.log_records
                ]

    def traces(self, body: bytes) -> None:
        request = ExportTraceServiceRequest.FromString(body)
        for resource in request.resource_spans:
            for scope in resource.scope_spans:
                self.spans += [span.name for span in scope.spans]

    def metric_names(self, body: bytes) -> None:
        request = ExportMetricsServiceRequest.FromString(body)
        for resource in request.resource_metrics:
            for scope in resource.scope_metrics:
                self.metrics += [metric.name for metric in scope.metrics]


def _handler(received: Received) -> type[BaseHTTPRequestHandler]:
    class Collector(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.paths.append(self.path)
            received.authorization.append(self.headers.get("Authorization"))
            if self.path == "/v1/metrics":
                received.metric_names(body)
            elif self.path.endswith("logs"):
                received.logs(body)
            else:
                received.traces(body)
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None: ...

    return Collector


@pytest.fixture
def collector() -> Iterator[tuple[str, Received]]:
    received = Received()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(received))
    thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", received
    server.shutdown()
    server.server_close()


def _closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port


def _span_through(telemetry: object) -> None:
    assert isinstance(telemetry, OtelTelemetry)
    with telemetry.span("orbit.task"):
        pass
    telemetry.close()


def _write_headers(tmp_path: Path, mode: int = 0o600) -> None:
    config = tmp_path / "config"
    config.mkdir(exist_ok=True)
    path = config / "otel-headers"
    path.write_text("# The collector's key.\nAuthorization: Bearer abc\n")
    path.chmod(mode)


def test_otlp_sends_spans_and_metrics_to_the_collector_with_the_headers_files_headers(
    tmp_path: Path, collector: tuple[str, Received]
) -> None:
    url, received = collector
    _write_headers(tmp_path)
    settings = TelemetrySettings(exporter="otlp", endpoint=url, headers_file="otel-headers")

    _span_through(start_telemetry(settings, _run(tmp_path)))

    assert sorted(received.paths) == ["/v1/metrics", "/v1/traces"]
    assert received.authorization == ["Bearer abc", "Bearer abc"]
    assert received.spans == ["orbit.task"]
    assert received.metrics == ["orbit.tasks"]


def test_otlp_sends_log_records_to_the_collector_redacting_the_headers_values(
    tmp_path: Path, collector: tuple[str, Received]
) -> None:
    url, received = collector
    _write_headers(tmp_path)
    settings = TelemetrySettings(exporter="otlp", endpoint=url, headers_file="otel-headers")
    telemetry = start_telemetry(settings, _run(tmp_path))

    telemetry.record("orbit.event", {"text": "sent Bearer abc", "key": "sk-ant-api03-x"})
    telemetry.close()

    assert "/v1/logs" in received.paths
    assert received.authorization == ["Bearer abc"] * len(received.paths)
    [(name, body)] = received.records
    assert name == "orbit.event"
    assert json.loads(body) == {
        "text": "sent [redacted:otlp-header]",
        "key": "[redacted:anthropic-key]",
    }


def test_otlp_cuts_a_log_records_text_field_past_log_field_kb(
    tmp_path: Path, collector: tuple[str, Received]
) -> None:
    url, received = collector
    settings = TelemetrySettings(exporter="otlp", endpoint=url, log_field_kb=1)
    telemetry = start_telemetry(settings, _run(tmp_path))

    telemetry.record("orbit.event", {"output": "x" * 4 * KILOBYTE})
    telemetry.close()

    [(_, body)] = received.records
    head, marker, tail = json.loads(body)["output"].split("\n")
    assert (len(head), len(tail)) == (512, 512)
    assert marker == "… 3 KB cut by orbit's log_field_kb …"


@pytest.mark.parametrize("size", [4 * KILOBYTE, 200 * KILOBYTE])
def test_with_log_field_kb_zero_otlp_sends_a_long_text_field_whole(
    tmp_path: Path, collector: tuple[str, Received], size: int
) -> None:
    url, received = collector
    settings = TelemetrySettings(exporter="otlp", endpoint=url, log_field_kb=0)
    telemetry = start_telemetry(settings, _run(tmp_path))

    telemetry.record("orbit.event", {"output": "x" * size})
    telemetry.close()

    [(_, body)] = received.records
    assert json.loads(body) == {"output": "x" * size}


def test_the_environments_logs_endpoint_overrides_the_configured_one(
    tmp_path: Path, collector: tuple[str, Received]
) -> None:
    url, received = collector
    settings = TelemetrySettings(exporter="otlp", endpoint=url)
    run = _run(tmp_path, {"OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": f"{url}/custom/logs"})
    telemetry = start_telemetry(settings, run)

    telemetry.record("orbit.event", {"text": "hi"})
    telemetry.close()

    assert "/custom/logs" in received.paths
    assert "/v1/logs" not in received.paths
    assert received.records == [("orbit.event", '{"text": "hi"}')]


def test_without_content_logs_otlp_sends_spans_but_no_log_records(
    tmp_path: Path, collector: tuple[str, Received]
) -> None:
    url, received = collector
    settings = TelemetrySettings(exporter="otlp", endpoint=url, content_logs=False)
    telemetry = start_telemetry(settings, _run(tmp_path))
    with telemetry.span("orbit.task"):
        telemetry.record("orbit.event", {"text": "hi"})
    telemetry.close()

    assert received.spans == ["orbit.task"]
    assert received.records == []
    assert "/v1/logs" not in received.paths


def test_the_environments_endpoint_overrides_the_configured_one(
    tmp_path: Path, collector: tuple[str, Received]
) -> None:
    url, received = collector
    settings = TelemetrySettings(exporter="otlp", endpoint=f"http://127.0.0.1:{_closed_port()}")
    run = _run(tmp_path, {"OTEL_EXPORTER_OTLP_ENDPOINT": url})

    _span_through(start_telemetry(settings, run))

    assert received.spans == ["orbit.task"]
    assert received.metrics == ["orbit.tasks"]


def test_a_headers_file_others_can_read_stops_telemetry_starting(tmp_path: Path) -> None:
    _write_headers(tmp_path, 0o644)
    settings = TelemetrySettings(exporter="otlp", headers_file="otel-headers")

    with pytest.raises(HeadersFileError, match="run chmod 600"):
        start_telemetry(settings, _run(tmp_path))


def test_the_headers_file_is_read_only_for_otlp(tmp_path: Path) -> None:
    settings = TelemetrySettings(exporter="file", headers_file="missing")

    start_telemetry(settings, _run(tmp_path)).close()


def test_closing_with_an_unreachable_collector_returns_in_time_warning_of_the_drop(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = TelemetrySettings(exporter="otlp", endpoint=f"http://127.0.0.1:{_closed_port()}")
    telemetry = start_telemetry(settings, _run(tmp_path), flush_wait=timedelta(seconds=0.5))
    with telemetry.span("orbit.task"):
        pass

    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="orbit.telemetry"):
        telemetry.close()

    assert time.monotonic() - started < 2
    dropped = [r.getMessage() for r in caplog.records if r.name == "orbit.telemetry.otel"]
    assert dropped == ["Telemetry dropped 1 spans it couldn't export."]


class Recorded(SpanExporter):
    made: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, **kwargs: Any) -> None:
        Recorded.made.append(kwargs)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return SpanExportResult.SUCCESS


class RecordedLogs(LogRecordExporter):
    def __init__(self, **kwargs: Any) -> None:
        Recorded.made.append(kwargs)

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return LogRecordExportResult.SUCCESS

    def shutdown(self) -> None: ...

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


class RecordedMetrics(MetricExporter):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__()
        Recorded.made.append(kwargs)

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: Any
    ) -> MetricExportResult:
        return MetricExportResult.SUCCESS

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return True

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None: ...


def test_otlp_over_grpc_sends_lowercase_headers_to_the_endpoint_as_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grpc = "opentelemetry.exporter.otlp.proto.grpc"
    monkeypatch.setattr(f"{grpc}.trace_exporter.OTLPSpanExporter", Recorded)
    monkeypatch.setattr(f"{grpc}.metric_exporter.OTLPMetricExporter", RecordedMetrics)
    monkeypatch.setattr(f"{grpc}._log_exporter.OTLPLogExporter", RecordedLogs)
    Recorded.made = []
    _write_headers(tmp_path)
    settings = TelemetrySettings(
        exporter="otlp", protocol="grpc", endpoint="collector:4317", headers_file="otel-headers"
    )

    start_telemetry(settings, _run(tmp_path)).close()

    made = {
        "endpoint": "collector:4317",
        "headers": {"authorization": "Bearer abc"},
        "timeout": 5.0,
    }
    assert Recorded.made == [made, made, made]
