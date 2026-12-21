"""The runtimes agents run on, by name, and the launchers a workspace's roles need: one for each
runtime an enabled role runs on, once its executable is found on PATH and recent enough."""

import shutil
from collections.abc import Mapping

import typer

from orbit.agent.api import (
    RUNNERS,
    AgentLauncher,
    Role,
    RunnerWiring,
    Spawner,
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


def build_launcher(
    name: str, spawner: Spawner, collector: AgentCollector = _NO_COLLECTOR
) -> AgentLauncher:
    """The launcher of the runtime ``name``, built by its class in :data:`~orbit.agent.RUNNERS`,
    whose agents start through ``spawner`` and send their own telemetry to ``collector`` if its
    runtime's do, having done the start-up recovery its runtime needs."""
    return RUNNERS[name].build(RunnerWiring(spawner, collector.endpoint, collector.protocol))


def build_runtimes(
    roles: Mapping[str, Role], spawner: Spawner, collector: AgentCollector = _NO_COLLECTOR
) -> dict[str, AgentLauncher]:
    """The launchers of the runtimes the enabled ``roles`` run on, by name, in order, whose
    agents start through ``spawner`` and send their own telemetry to ``collector``: a runtime
    no enabled role runs on is neither looked for nor built.

    Raises :class:`WorkspaceUnavailable`, naming the roles, the runtime and what to install, if
    a runtime's executable isn't on PATH, or what to update, if it's older than the runtime
    accepts.
    """
    used = runtime_roles(roles)
    for name, users in used.items():
        _check_on_path(name, users)
        _check_version(name, users)
    return {name: build_launcher(name, spawner, collector) for name in used}


def _check_on_path(name: str, users: tuple[str, ...]) -> None:
    """Raise :class:`WorkspaceUnavailable` unless the executable of the runtime ``name``, which
    the roles ``users`` run on, is on PATH."""
    description = RUNNERS[name].description
    if shutil.which(description.executable) is None:
        raise WorkspaceUnavailable(
            not_on_path(name, users, description.executable, description.install)
        )


def _check_version(name: str, users: tuple[str, ...]) -> None:
    """Raise :class:`WorkspaceUnavailable` if the executable of the runtime ``name``, which the
    roles ``users`` run on, says it's older than the runtime accepts. An executable whose
    version can't be told is let be."""
    description = RUNNERS[name].description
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
