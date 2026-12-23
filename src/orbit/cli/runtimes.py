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
    return RUNNERS[name].build(RunnerWiring(spawner, collector.endpoint, collector.protocol))


def build_runtimes(
    roles: Mapping[str, Role], spawner: Spawner, collector: AgentCollector = _NO_COLLECTOR
) -> dict[str, AgentLauncher]:
    return {name: build_launcher(name, spawner, collector) for name in runtime_roles(roles)}


def given_runtime(runtime: str | None) -> str | None:
    """The runtime ``--runtime`` gives, if any; exits with status 2 if this version of orbit doesn't
    know it."""
    if runtime is not None and not knows_runtime(runtime):
        typer.echo(f"--runtime {runtime}: {known_runtimes()}", err=True)
        raise typer.Exit(2)
    return runtime
