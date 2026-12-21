"""The runtimes agents run on, by name, and the launchers a workspace's roles need: one for each
runtime an enabled role runs on."""

from collections.abc import Mapping

import typer

from orbit.agent.api import (
    RUNNERS,
    AgentLauncher,
    Role,
    RunnerWiring,
    Spawner,
    known_runtimes,
    knows_runtime,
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
    no enabled role runs on isn't built. Each runtime's executable is looked for only where a
    turn runs it, in its habitat's container."""
    return {name: build_launcher(name, spawner, collector) for name in runtime_roles(roles)}


def given_runtime(runtime: str | None) -> str | None:
    """The runtime ``--runtime`` gives, ``runtime``, if any.

    Exits with status 2 if this version of orbit doesn't know it, naming those it does.
    """
    if runtime is not None and not knows_runtime(runtime):
        typer.echo(f"--runtime {runtime}: {known_runtimes()}", err=True)
        raise typer.Exit(2)
    return runtime
