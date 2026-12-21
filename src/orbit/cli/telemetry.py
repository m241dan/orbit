"""Starting the telemetry the user config asks for, and stopping it on exit."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from orbit.agent.api import ConfigError, read_user_config
from orbit.cli.errors import exit_on, read_configured
from orbit.telemetry import (
    AgentCollector,
    HeadersFileError,
    RunningTelemetry,
    TelemetryConfigError,
    TelemetryNotInstalled,
    TelemetryRun,
    TelemetrySettings,
    agent_collector,
    load_telemetry,
    start_telemetry,
)


def _telemetry_settings(config_dir: Path) -> TelemetrySettings:
    """The telemetry settings in the user config in ``config_dir``.

    Exits with status 2 if the file is invalid.
    """
    return read_configured(
        lambda: read_user_config(config_dir, load_telemetry_settings, TelemetrySettings())
    )


def find_agent_collector(run: TelemetryRun) -> AgentCollector:
    """Where the agents of orbit running as ``run`` says send their telemetry, as the user
    config and the environment say.

    Exits with status 2 if the config is invalid.
    """
    return agent_collector(_telemetry_settings(run.config_dir), run.environ)


def load_telemetry_settings(data: dict[str, Any]) -> TelemetrySettings:
    """The telemetry settings in ``data``; raises :class:`ConfigError` if they're invalid."""
    try:
        return load_telemetry(data)
    except TelemetryConfigError as exc:
        raise ConfigError(str(exc)) from None


@contextmanager
def run_telemetry(run: TelemetryRun) -> Iterator[RunningTelemetry]:
    """Run the block with the telemetry the user config asks for, for orbit running as ``run``
    says, then flush and stop it.

    Exits with status 2 if the config is invalid, the headers file can't be used, or telemetry
    is configured without the extra that installs it.
    """
    settings = _telemetry_settings(run.config_dir)
    with exit_on(HeadersFileError, TelemetryNotInstalled):
        telemetry = start_telemetry(settings, run)
    try:
        yield telemetry
    finally:
        telemetry.close()
