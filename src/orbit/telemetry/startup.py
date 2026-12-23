from datetime import timedelta
from typing import Protocol

from orbit.telemetry.headers import read_headers
from orbit.telemetry.run import FLUSH_WAIT, TelemetryRun
from orbit.telemetry.settings import TelemetrySettings
from orbit.tracing import Gauges, NoGauges, NoTelemetry, Telemetry

_NO_GAUGES = NoGauges()


class TelemetryNotInstalled(Exception):
    pass


class RunningTelemetry(Telemetry, Protocol):
    @property
    def gauges(self) -> Gauges: ...

    def close(self) -> None:
        """Export what's left, waiting a short while at most, and stop."""
        ...


class Off(NoTelemetry):
    @property
    def gauges(self) -> NoGauges:
        return _NO_GAUGES

    def close(self) -> None: ...


def start_telemetry(
    settings: TelemetrySettings,
    run: TelemetryRun,
    flush_wait: timedelta = FLUSH_WAIT,
) -> RunningTelemetry:
    """The telemetry ``settings`` ask for; with no exporter, :class:`Off`, importing nothing of
    OpenTelemetry. Raises :class:`HeadersFileError` if the headers file can't be used, and
    :class:`TelemetryNotInstalled` if OpenTelemetry can't be imported."""
    if settings.exporter == "none":
        return Off()
    path = settings.headers_path(run.config_dir) if settings.exporter == "otlp" else None
    headers = read_headers(path) if path else {}
    try:
        from orbit.telemetry.exporters import started

        return started(settings, run, headers, flush_wait)
    except ImportError:
        raise TelemetryNotInstalled(
            f"Telemetry is configured but not installed: pip install 'orbit[{settings.extra}]'"
        ) from None
