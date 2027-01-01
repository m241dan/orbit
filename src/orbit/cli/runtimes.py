from collections.abc import Mapping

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
from orbit.cli.errors import refuse
from orbit.telemetry import AgentCollector
from orbit.tracing import Telemetry

_NO_COLLECTOR = AgentCollector()


def build_launcher(
    name: str, spawner: Spawner, telemetry: Telemetry, collector: AgentCollector = _NO_COLLECTOR
) -> AgentLauncher:
    wiring = RunnerWiring(spawner, telemetry, collector.endpoint, collector.protocol)
    return RUNNERS[name].build(wiring)


def build_runtimes(
    roles: Mapping[str, Role],
    spawner: Spawner,
    telemetry: Telemetry,
    collector: AgentCollector = _NO_COLLECTOR,
) -> dict[str, AgentLauncher]:
    return {
        name: build_launcher(name, spawner, telemetry, collector) for name in runtime_roles(roles)
    }


def given_runtime(runtime: str | None) -> str | None:
    """The runtime ``--runtime`` gives, if any; exits with status 2 if this version of orbit doesn't
    know it."""
    if runtime is not None and not knows_runtime(runtime):
        refuse(f"--runtime {runtime}: {known_runtimes()}")
    return runtime
