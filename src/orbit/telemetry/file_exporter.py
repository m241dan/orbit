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

from orbit.protocol.privacy import PRIVATE_DIRECTORY, PRIVATE_FILE
from orbit.wording import word_os_error

logger = logging.getLogger(__name__)

_IDS = ("traceId", "spanId", "parentSpanId")
_ATTRIBUTES = "attributes"


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Rotation:
    max_bytes: int
    keep: int


class JsonLines:
    def __init__(
        self, directory: Path, kind: str, rotation: Rotation, clock: Callable[[], datetime]
    ) -> None:
        self.directory = directory
        self._kind = kind
        self._rotation = rotation
        self._clock = clock
        self._current: Path | None = None

    def write(self, request: dict[str, Any]) -> None:
        """Append ``request`` as one line of JSON, rotating first if it would grow the file too big.
        Raises :class:`OSError` if it can't be written."""
        line = (json.dumps(request, separators=(",", ":")) + "\n").encode()
        path = self._file_for(len(line))
        with path.open("ab") as file:
            file.write(line)

    def _file_for(self, size: int) -> Path:
        current = self._current
        if current is None or not current.exists():
            return self._started()
        if current.stat().st_size + size > self._rotation.max_bytes:
            return self._started()
        return current

    def _started(self) -> Path:
        self.directory.mkdir(mode=PRIVATE_DIRECTORY, parents=True, exist_ok=True)
        stamp = self._clock().strftime("%Y%m%dT%H%M%S%fZ")
        self._current = self.directory / f"{self._kind}-{stamp}-{os.getpid()}.jsonl"
        self._current.touch(mode=PRIVATE_FILE)
        for old in sorted(self.directory.glob(f"{self._kind}-*.jsonl"))[: -self._rotation.keep]:
            old.unlink(missing_ok=True)
        return self._current


class OtlpJsonFileExporter(SpanExporter):
    def __init__(
        self, directory: Path, rotation: Rotation, clock: Callable[[], datetime] = _now
    ) -> None:
        self._lines = JsonLines(directory, "spans", rotation, clock)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return _write_line(
            self._lines,
            encode_otlp_spans(spans),
            "spans",
            SpanExportResult.SUCCESS,
            SpanExportResult.FAILURE,
        )

    def shutdown(self) -> None: ...

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


class OtlpJsonMetricsFileExporter(MetricExporter):
    def __init__(
        self, directory: Path, rotation: Rotation, clock: Callable[[], datetime] = _now
    ) -> None:
        super().__init__()
        self._lines = JsonLines(directory, "metrics", rotation, clock)

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: Any
    ) -> MetricExportResult:
        return _write_line(
            self._lines,
            encode_otlp_metrics(metrics_data),
            "metrics",
            MetricExportResult.SUCCESS,
            MetricExportResult.FAILURE,
        )

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: Any) -> None: ...

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return True


class OtlpJsonLogsFileExporter(LogRecordExporter):
    def __init__(
        self, directory: Path, rotation: Rotation, clock: Callable[[], datetime] = _now
    ) -> None:
        self._lines = JsonLines(directory, "logs", rotation, clock)

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return _write_line(
            self._lines,
            encode_otlp_logs(batch),
            "log records",
            LogRecordExportResult.SUCCESS,
            LogRecordExportResult.FAILURE,
        )

    def shutdown(self) -> None: ...

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def _write_line[R](
    lines: JsonLines, request: dict[str, Any], signal: str, written: R, failed: R
) -> R:
    try:
        lines.write(request)
    except OSError as exc:
        logger.warning(
            "Telemetry couldn't write %s to %s: %s", signal, lines.directory, word_os_error(exc)
        )
        return failed
    return written


def encode_otlp_spans(spans: Sequence[ReadableSpan]) -> dict[str, Any]:
    return _convert_ids(MessageToDict(encode_spans(spans)))


def encode_otlp_metrics(metrics_data: MetricsData) -> dict[str, Any]:
    return _convert_ids(MessageToDict(encode_metrics(metrics_data)))


def encode_otlp_logs(batch: Sequence[ReadableLogRecord]) -> dict[str, Any]:
    return _convert_ids(MessageToDict(encode_logs(batch)))


def _convert_ids(request: dict[str, Any]) -> dict[str, Any]:
    return {key: _convert_entry(key, item) for key, item in request.items()}


def _convert_entry(key: str, item: Any) -> Any:
    if key in _IDS:
        return base64.b64decode(item).hex()
    if key == _ATTRIBUTES:
        return item
    return _convert_nested(item)


def _convert_nested(item: Any) -> Any:
    match item:
        case dict():
            return _convert_ids(item)
        case list():
            return [_convert_nested(each) for each in item]
        case _:
            return item
