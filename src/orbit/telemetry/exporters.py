"""The OpenTelemetry pipeline the telemetry settings ask for: its exporters, for spans, metrics
and log records, and its resource."""

import socket
import sys
import uuid
from collections.abc import Mapping
from datetime import timedelta

from opentelemetry.sdk._logs.export import LogRecordExporter
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    MetricExporter,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SpanExporter

from orbit import __version__
from orbit.telemetry.file_exporter import (
    OtlpJsonFileExporter,
    OtlpJsonLogsFileExporter,
    OtlpJsonMetricsFileExporter,
    Rotation,
)
from orbit.telemetry.otel import (
    KILOBYTE,
    LogPipeline,
    OtelTelemetry,
    convert_to_millis,
    otel_telemetry,
)
from orbit.telemetry.run import TelemetryRun
from orbit.telemetry.settings import (
    OtlpTarget,
    TelemetrySettings,
    collect_otlp_secrets,
    otlp_target,
)

MEGABYTE = 1024 * 1024

Exporters = tuple[SpanExporter, MetricExporter, LogRecordExporter | None]
"""Where spans go, where metrics go, and where log records go, if anywhere."""


def started(
    settings: TelemetrySettings,
    run: TelemetryRun,
    headers: Mapping[str, str],
    flush_wait: timedelta,
) -> OtelTelemetry:
    """Telemetry exporting as ``settings`` say, over OTLP with the headers file's ``headers``,
    for orbit running as ``run`` says, flushing for at most ``flush_wait`` on exit."""
    spans, metrics, logs = _exporters(settings, run, headers, flush_wait)
    reader = PeriodicExportingMetricReader(
        metrics,
        export_interval_millis=settings.metrics_interval_s * 1000,
        export_timeout_millis=convert_to_millis(flush_wait),
    )
    pipeline = (
        LogPipeline(
            logs,
            settings.log_field_kb * KILOBYTE,
            collect_otlp_secrets(settings, headers, run.environ),
        )
        if logs is not None
        else None
    )
    return otel_telemetry(spans, reader, resource(settings, run), flush_wait, pipeline)


def resource(settings: TelemetrySettings, run: TelemetryRun) -> Resource:
    """What the spans and metrics of orbit running as ``run`` says describe it as: its service
    name, version and namespace, an instance id new each start, and the host's name."""
    return Resource.create(
        {
            "service.name": settings.service_name,
            "service.version": __version__,
            "service.namespace": run.namespace,
            "service.instance.id": str(uuid.uuid4()),
            "host.name": socket.gethostname(),
        }
    )


def _exporters(
    settings: TelemetrySettings,
    run: TelemetryRun,
    headers: Mapping[str, str],
    flush_wait: timedelta,
) -> Exporters:
    """The exporters ``settings`` name: to stderr, to files in the state directory, or over OTLP
    with ``headers``, giving up on a request after ``flush_wait``; log records go to files or over
    OTLP, never to stderr, and only if ``settings`` turn them on."""
    if settings.exporter == "console":
        spans = ConsoleSpanExporter(service_name=settings.service_name, out=sys.stderr)
        return spans, ConsoleMetricExporter(out=sys.stderr), None
    if settings.exporter == "file":
        directory = run.state_dir / "telemetry"
        rotation = Rotation(settings.file_max_mb * MEGABYTE, settings.file_keep)
        return (
            OtlpJsonFileExporter(directory, rotation),
            OtlpJsonMetricsFileExporter(directory, rotation),
            OtlpJsonLogsFileExporter(directory, rotation) if settings.content_logs else None,
        )
    traces = otlp_target(settings, headers, run.environ, "traces")
    metrics = otlp_target(settings, headers, run.environ, "metrics")
    logs = otlp_target(settings, headers, run.environ, "logs") if settings.content_logs else None
    if settings.protocol == "grpc":
        return _grpc(traces, metrics, logs, flush_wait)
    return _http(traces, metrics, logs, flush_wait)


def _http(
    traces: OtlpTarget, metrics: OtlpTarget, logs: OtlpTarget | None, flush_wait: timedelta
) -> Exporters:
    """Exporters sending spans to ``traces``, metrics to ``metrics`` and log records to
    ``logs``, if given, over OTLP/HTTP with protobuf, giving up on a request after
    ``flush_wait``."""
    from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return (
        OTLPSpanExporter(
            endpoint=traces.endpoint,
            headers=dict(traces.headers),
            timeout=flush_wait.total_seconds(),
        ),
        OTLPMetricExporter(
            endpoint=metrics.endpoint,
            headers=dict(metrics.headers),
            timeout=flush_wait.total_seconds(),
        ),
        OTLPLogExporter(
            endpoint=logs.endpoint, headers=dict(logs.headers), timeout=flush_wait.total_seconds()
        )
        if logs is not None
        else None,
    )


def _grpc(
    traces: OtlpTarget, metrics: OtlpTarget, logs: OtlpTarget | None, flush_wait: timedelta
) -> Exporters:
    """Exporters sending spans to ``traces``, metrics to ``metrics`` and log records to
    ``logs``, if given, over OTLP/gRPC, giving up on a request after ``flush_wait``."""
    from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

    return (
        OTLPSpanExporter(
            endpoint=traces.endpoint, headers=_lower(traces), timeout=flush_wait.total_seconds()
        ),
        OTLPMetricExporter(
            endpoint=metrics.endpoint, headers=_lower(metrics), timeout=flush_wait.total_seconds()
        ),
        OTLPLogExporter(
            endpoint=logs.endpoint, headers=_lower(logs), timeout=flush_wait.total_seconds()
        )
        if logs is not None
        else None,
    )


def _lower(target: OtlpTarget) -> dict[str, str]:
    """``target``'s headers, named in lowercase, as gRPC takes them."""
    return {name.lower(): value for name, value in target.headers.items()}
