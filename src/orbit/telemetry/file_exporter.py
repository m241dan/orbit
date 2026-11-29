"""Spans, metrics and log records written as OTLP JSON, one ``ExportTraceServiceRequest``,
``ExportMetricsServiceRequest`` or ``ExportLogsServiceRequest`` per line, as the Collector's
``otlpjsonfile`` receiver reads them."""

import base64
import json
import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from google.protobuf.json_format import MessageToDict
from opentelemetry.exporter.otlp.proto.common._log_encoder import encode_logs
from opentelemetry.exporter.otlp.proto.common.metrics_encoder import encode_metrics
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, MetricsData
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

logger = logging.getLogger(__name__)

_IDS = ("traceId", "spanId", "parentSpanId")
"""The fields of spans, links, log records and exemplars OTLP JSON writes in hex, where
protobuf's JSON has base64."""


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Rotation:
    """How span, metrics and logs files rotate: a new one before a line would take the current one
    past ``max_bytes``, keeping the newest ``keep``."""

    max_bytes: int
    keep: int


class JsonLines:
    """Writes lines to ``<kind>-*.jsonl`` files in ``directory``, rotated as ``rotation`` says,
    each named for when ``clock`` says it was started."""

    def __init__(
        self, directory: Path, kind: str, rotation: Rotation, clock: Callable[[], datetime]
    ) -> None:
        self.directory = directory
        self._kind = kind
        self._rotation = rotation
        self._clock = clock
        self._current: Path | None = None

    def write(self, request: dict[str, Any]) -> None:
        """Append ``request`` as one line of JSON to the current file, or a new one if it would
        grow too big.

        Raises :class:`OSError` if it can't be written.
        """
        line = (json.dumps(request, separators=(",", ":")) + "\n").encode()
        path = self._file_for(len(line))
        with path.open("ab") as file:
            file.write(line)

    def _file_for(self, size: int) -> Path:
        """The file a line of ``size`` bytes goes in, a new one if the current one is missing,
        or would grow past the limit with it."""
        current = self._current
        if current is None or not current.exists():
            return self._started()
        if current.stat().st_size + size > self._rotation.max_bytes:
            return self._started()
        return current

    def _started(self) -> Path:
        """A new, empty file, named for now, the oldest ones removed so it's among the newest
        kept."""
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = self._clock().strftime("%Y%m%dT%H%M%S%fZ")
        self._current = self.directory / f"{self._kind}-{stamp}-{os.getpid()}.jsonl"
        self._current.touch(mode=0o600)
        for old in sorted(self.directory.glob(f"{self._kind}-*.jsonl"))[: -self._rotation.keep]:
            old.unlink(missing_ok=True)
        return self._current


class OtlpJsonFileExporter(SpanExporter):
    """Writes spans to ``spans-*.jsonl`` files in ``directory``, rotated as ``rotation`` says,
    each named for when ``clock`` says it was started."""

    def __init__(
        self, directory: Path, rotation: Rotation, clock: Callable[[], datetime] = _now
    ) -> None:
        self._lines = JsonLines(directory, "spans", rotation, clock)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Write ``spans`` as one line; a failure to write is a failed export, logged as a
        warning, as the SDK doesn't log it."""
        try:
            self._lines.write(otlp_json(spans))
        except OSError as exc:
            logger.warning("Telemetry couldn't write spans to %s: %s", self._lines.directory, exc)
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        """Nothing is held open between exports."""

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Every export is written before it returns, so there's nothing to flush."""
        return True


class OtlpJsonMetricsFileExporter(MetricExporter):
    """Writes metrics to ``metrics-*.jsonl`` files in ``directory``, rotated as ``rotation``
    says, each named for when ``clock`` says it was started."""

    def __init__(
        self, directory: Path, rotation: Rotation, clock: Callable[[], datetime] = _now
    ) -> None:
        super().__init__()
        self._lines = JsonLines(directory, "metrics", rotation, clock)

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: Any
    ) -> MetricExportResult:
        """Write ``metrics_data`` as one line; a failure to write is a failed export, logged as
        a warning, as the SDK doesn't log it."""
        try:
            self._lines.write(otlp_json_metrics(metrics_data))
        except OSError as exc:
            directory = self._lines.directory
            logger.warning("Telemetry couldn't write metrics to %s: %s", directory, exc)
            return MetricExportResult.FAILURE
        return MetricExportResult.SUCCESS

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None:
        """Nothing is held open between exports."""

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        """Every export is written before it returns, so there's nothing to flush."""
        return True


class OtlpJsonLogsFileExporter(LogRecordExporter):
    """Writes log records to ``logs-*.jsonl`` files in ``directory``, rotated as ``rotation``
    says, each named for when ``clock`` says it was started."""

    def __init__(
        self, directory: Path, rotation: Rotation, clock: Callable[[], datetime] = _now
    ) -> None:
        self._lines = JsonLines(directory, "logs", rotation, clock)

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        """Write ``batch`` as one line; a failure to write is a failed export, logged as a
        warning, as the SDK doesn't log it."""
        try:
            self._lines.write(encode_otlp_json_logs(batch))
        except OSError as exc:
            directory = self._lines.directory
            logger.warning("Telemetry couldn't write log records to %s: %s", directory, exc)
            return LogRecordExportResult.FAILURE
        return LogRecordExportResult.SUCCESS

    def shutdown(self) -> None:
        """Nothing is held open between exports."""

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Every export is written before it returns, so there's nothing to flush."""
        return True


def otlp_json(spans: Sequence[ReadableSpan]) -> dict[str, Any]:
    """``spans`` as an OTLP JSON ``ExportTraceServiceRequest``."""
    request = MessageToDict(encode_spans(spans))
    for resource in request.get("resourceSpans", []):
        for scope in resource.get("scopeSpans", []):
            for span in scope.get("spans", []):
                _hex_ids(span)
                for link in span.get("links", []):
                    _hex_ids(link)
    return request


def otlp_json_metrics(metrics_data: MetricsData) -> dict[str, Any]:
    """``metrics_data`` as an OTLP JSON ``ExportMetricsServiceRequest``, its exemplars' ids in
    hex."""
    request = MessageToDict(encode_metrics(metrics_data))
    for resource in request.get("resourceMetrics", []):
        for scope in resource.get("scopeMetrics", []):
            for metric in scope.get("metrics", []):
                for exemplar in _collect_exemplars(metric):
                    _hex_ids(exemplar)
    return request


def _collect_exemplars(metric: dict[str, Any]) -> list[dict[str, Any]]:
    """The exemplars of OTLP JSON ``metric``'s points, whatever kind of metric it is."""
    return [
        exemplar for point in _collect_points(metric) for exemplar in point.get("exemplars", [])
    ]


def _collect_points(metric: dict[str, Any]) -> list[dict[str, Any]]:
    """The points of OTLP JSON ``metric``, whatever kind of metric it is."""
    data = [value for value in metric.values() if isinstance(value, dict)]
    return [point for each in data for point in each.get("dataPoints", [])]


def encode_otlp_json_logs(batch: Sequence[ReadableLogRecord]) -> dict[str, Any]:
    """``batch`` as an OTLP JSON ``ExportLogsServiceRequest``."""
    request = MessageToDict(encode_logs(batch))
    for resource in request.get("resourceLogs", []):
        for scope in resource.get("scopeLogs", []):
            for record in scope.get("logRecords", []):
                _hex_ids(record)
    return request


def _hex_ids(item: dict[str, Any]) -> None:
    """Write ``item``'s ids in hex, as OTLP JSON does, rather than protobuf JSON's base64."""
    for key in _IDS:
        if key in item:
            item[key] = base64.b64decode(item[key]).hex()
