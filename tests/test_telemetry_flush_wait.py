"""The flush wait reaching the OpenTelemetry SDK's providers and readers in milliseconds."""

import importlib
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

import pytest
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter

from orbit.telemetry import TelemetryRun, TelemetrySettings, start_telemetry
from orbit.telemetry.exporters import started
from orbit.telemetry.otel import convert_to_millis

Timeouts = list[tuple[str, float | None]]
"""Each SDK call given a timeout, by what it was, and the milliseconds it was given."""


@pytest.fixture
def timeouts(monkeypatch: pytest.MonkeyPatch) -> Timeouts:
    """The timeouts the SDK's providers, readers and processors are given from now on."""
    given: Timeouts = []

    class Tracers(TracerProvider):
        def force_flush(self, timeout_millis: int = 30000) -> bool:
            given.append(("spans flush", timeout_millis))
            return super().force_flush(timeout_millis)

    class Meters(MeterProvider):
        def shutdown(self, timeout_millis: float = 30000) -> None:
            given.append(("meters shutdown", timeout_millis))
            super().shutdown(timeout_millis)

    class Loggers(LoggerProvider):
        def force_flush(self, timeout_millis: int = 30000) -> bool:
            given.append(("logs flush", timeout_millis))
            return super().force_flush(timeout_millis)

    class Batches(BatchLogRecordProcessor):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            given.append(("logs export", kwargs["export_timeout_millis"]))
            super().__init__(*args, **kwargs)

    class Readers(PeriodicExportingMetricReader):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            given.append(("metrics export", kwargs["export_timeout_millis"]))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("orbit.telemetry.otel.TracerProvider", Tracers)
    monkeypatch.setattr("orbit.telemetry.otel.MeterProvider", Meters)
    monkeypatch.setattr("orbit.telemetry.otel.LoggerProvider", Loggers)
    monkeypatch.setattr("orbit.telemetry.otel.BatchLogRecordProcessor", Batches)
    monkeypatch.setattr("orbit.telemetry.exporters.PeriodicExportingMetricReader", Readers)
    return given


def _run(tmp_path: Path) -> TelemetryRun:
    return TelemetryRun("orbit-serve", tmp_path / "config", tmp_path / "state", {})


def _all(milliseconds: float) -> Timeouts:
    return [
        ("metrics export", milliseconds),
        ("logs export", milliseconds),
        ("spans flush", milliseconds),
        ("meters shutdown", milliseconds),
        ("logs flush", milliseconds),
    ]


def test_the_sdk_waits_the_five_second_flush_wait_in_milliseconds(
    tmp_path: Path, timeouts: Timeouts
) -> None:
    start_telemetry(TelemetrySettings(exporter="file"), _run(tmp_path)).close()

    assert sorted(timeouts) == sorted(_all(5000))


def test_a_custom_flush_wait_reaches_the_sdk_in_milliseconds(
    tmp_path: Path, timeouts: Timeouts
) -> None:
    settings = TelemetrySettings(exporter="file")

    start_telemetry(settings, _run(tmp_path), flush_wait=timedelta(seconds=1.5)).close()

    assert sorted(timeouts) == sorted(_all(1500))


@pytest.mark.parametrize(
    ("duration", "milliseconds"),
    [(timedelta(seconds=5), 5000), (timedelta(milliseconds=250), 250), (timedelta(), 0)],
)
def test_a_duration_is_given_in_whole_milliseconds(duration: timedelta, milliseconds: int) -> None:
    assert convert_to_millis(duration) == milliseconds


def _http_timeout(exporter: Any) -> float:
    """The seconds an OTLP/HTTP ``exporter`` waits on a request, kept on its client."""
    timeout: float = exporter._client._timeout
    return timeout


def _grpc_timeout(exporter: Any) -> float:
    """The seconds an OTLP/gRPC ``exporter`` waits on a request, kept on itself."""
    timeout: float = exporter._timeout
    return timeout


@pytest.mark.parametrize(
    ("protocol", "package", "stored_timeout"),
    [("http/protobuf", "http", _http_timeout), ("grpc", "grpc", _grpc_timeout)],
)
def test_the_otlp_span_exporter_gives_up_on_a_request_after_the_flush_wait(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    protocol: Literal["http/protobuf", "grpc"],
    package: str,
    stored_timeout: Callable[[Any], float],
) -> None:
    made: list[SpanExporter] = []
    module = f"opentelemetry.exporter.otlp.proto.{package}.trace_exporter"
    exporter = importlib.import_module(module).OTLPSpanExporter

    def recorded(**kwargs: Any) -> SpanExporter:
        made.append(exporter(**kwargs))
        return made[-1]

    monkeypatch.setattr(f"{module}.OTLPSpanExporter", recorded)
    settings = TelemetrySettings(exporter="otlp", protocol=protocol, endpoint="127.0.0.1:4317")

    started(settings, _run(tmp_path), {}, timedelta(seconds=1.5)).close()

    assert [stored_timeout(span_exporter) for span_exporter in made] == [1.5]
