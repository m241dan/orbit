"""The runtimes agents run on, by name, and the launchers a workspace's roles need: one for each
runtime an enabled role runs on, once its executable is found on PATH and recent enough."""

import shutil
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

import typer

from orbit.agent import (
    CLAUDE,
    KIRO,
    RUNTIME_DESCRIPTIONS,
    AgentLauncher,
    ClaudeCliRunner,
    KiroAcpRunner,
    Role,
    WorkspaceUnavailable,
    known_runtimes,
    knows_runtime,
    not_on_path,
    read_version,
    refuse_outdated,
    runtime_roles,
)
from orbit.telemetry import AgentCollector

_NO_COLLECTOR = AgentCollector()


def _claude(collector: AgentCollector) -> AgentLauncher:
    """Claude Code's launcher, whose agents send their own telemetry to ``collector``."""
    return ClaudeCliRunner(endpoint=collector.endpoint, protocol=collector.protocol)


def _kiro(collector: AgentCollector) -> AgentLauncher:
    """Kiro's launcher, having swept away the agent configs crashed runs left behind; Kiro's
    agents send no telemetry of their own to ``collector``."""
    runner = KiroAcpRunner()
    runner.sweep(datetime.now(UTC))
    return runner


RUNTIMES: dict[str, Callable[[AgentCollector], AgentLauncher]] = {CLAUDE: _claude, KIRO: _kiro}
"""What makes the launcher of each runtime this version of orbit knows, by name, whose agents
send their own telemetry to a collector; what the runtime is, start-up reads from
:data:`~orbit.agent.RUNTIME_DESCRIPTIONS`."""


def build_runtimes(
    roles: Mapping[str, Role], collector: AgentCollector = _NO_COLLECTOR
) -> dict[str, AgentLauncher]:
    """The launchers of the runtimes the enabled ``roles`` run on, by name, in order, whose
    agents send their own telemetry to ``collector``: a runtime no enabled role runs on is
    neither looked for nor built.

    Raises :class:`WorkspaceUnavailable`, naming the roles, the runtime and what to install, if
    a runtime's executable isn't on PATH, or what to update, if it's older than the runtime
    accepts.
    """
    used = runtime_roles(roles)
    for name, users in used.items():
        _check_on_path(name, users)
        _check_version(name, users)
    return {name: RUNTIMES[name](collector) for name in used}


def _check_on_path(name: str, users: tuple[str, ...]) -> None:
    """Raise :class:`WorkspaceUnavailable` unless the executable of the runtime ``name``, which
    the roles ``users`` run on, is on PATH."""
    description = RUNTIME_DESCRIPTIONS[name]
    if shutil.which(description.executable) is None:
        raise WorkspaceUnavailable(
            not_on_path(name, users, description.executable, description.install)
        )


def _check_version(name: str, users: tuple[str, ...]) -> None:
    """Raise :class:`WorkspaceUnavailable` if the executable of the runtime ``name``, which the
    roles ``users`` run on, says it's older than the runtime accepts. An executable whose
    version can't be told is let be."""
    description = RUNTIME_DESCRIPTIONS[name]
    required = description.minimum
    if required is None:
        return
    output = read_version(description.executable, required.argument)
    refusal = refuse_outdated(name, users, description.executable, required, output)
    if refusal is not None:
        raise WorkspaceUnavailable(refusal)


def given_runtime(runtime: str | None) -> str | None:
    """The runtime ``--runtime`` gives, ``runtime``, if any.

    Exits with status 2 if this version of orbit doesn't know it, naming those it does.
    """
    if runtime is not None and not knows_runtime(runtime):
        typer.echo(f"--runtime {runtime}: {known_runtimes()}", err=True)
        raise typer.Exit(2)
    return runtime
