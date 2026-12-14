"""The run containers a previous orbit left: with habitats on, a control plane starting removes
every container carrying :data:`RUN_LABELS` through the runtime before any workspace's work
starts, keeping the gateway, and goes on starting when the runtime fails it, the failure on an
``orbit.habitat.prune`` span."""

import asyncio
from collections.abc import Callable, Mapping

from opentelemetry.trace import StatusCode

from orbit.agent import WorkspaceHost
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.domain.containers import (
    RUN_LABELS,
    STARTED_BY_LABEL,
    ContainerSpec,
    RunNetwork,
)
from orbit.agent.domain.runner_networks import GATEWAY_LABEL
from orbit.agent.domain.turn_specs import TurnFacts, TurnSpecParts, build_turn_spec
from orbit.tracing import SpanName
from tests.agent_fakes import claims_done, habitat_detecting_of, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts
from tests.habitat_hosts import MIRROR, ON, TRACKED, tree_tracking
from tests.telemetry_helpers import Traced

WORKSPACE = "w1"
LEFTOVER = build_turn_spec(
    TurnSpecParts("sha256:slice", (), {}, TurnFacts(WORKSPACE, "7", "coder", "agent-3"), 4096)
)
"""The container of a turn a previous orbit left running."""

GATEWAY = ContainerSpec(
    image="localhost/orbit-gateway:latest",
    user="0:0",
    binds=(),
    env={},
    network=RunNetwork(WORKSPACE),
    memory_mb=None,
    cpus=None,
    labels={GATEWAY_LABEL: "http://orbit:18779/mcp"},
)
"""The runner's gateway, which outlives orbit."""

PRUNE_FAILURE = "the runner isn't answering"


class WitnessRuntime(FakeBuildRuntime):
    """A build runtime holding a previous orbit's turn container and the gateway, noting in
    :attr:`working_at_prune` whether :attr:`working` said work had started when each prune
    came."""

    def __init__(self) -> None:
        super().__init__()
        self.started = [("leftover", LEFTOVER), ("gateway", GATEWAY)]
        self.working: Callable[[], bool] = lambda: False
        self.working_at_prune: list[bool] = []

    async def prune(self, labels: Mapping[str, str]) -> None:
        self.working_at_prune.append(self.working())
        await super().prune(labels)


def habitat_host(runtime: FakeBuildRuntime) -> WorkspaceHost:
    """The workspace ``w1`` with habitats on, detecting and building its habitat with
    ``runtime`` once its background work starts."""
    session, _, _ = session_for(
        claims_done,
        tree=tree_tracking(*TRACKED),
        workspace_id=WORKSPACE,
        habitats=ON,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), MIRROR),
        gateway=GatewayLink(runtime, "orbit", WORKSPACE),
    )
    return session


def test_run_containers_are_found_by_the_label_orbit_serve_starts_them_with() -> None:
    assert RUN_LABELS == {STARTED_BY_LABEL: "serve"}


async def test_a_restart_removes_a_previous_orbits_run_container_and_keeps_the_gateway() -> None:
    runtime = WitnessRuntime()
    host = habitat_host(runtime)
    plane = ControlPlane([host], parts=PlaneParts(prune_containers=runtime.prune))

    await plane.start()

    assert runtime.prunes == [RUN_LABELS]
    assert (runtime.stopped, runtime.running) == (["leftover"], ["gateway"])
    await host.close()


async def test_a_restart_removes_the_leftovers_before_any_workspace_starts_its_work() -> None:
    runtime = WitnessRuntime()
    host = habitat_host(runtime)
    runtime.working = lambda: habitat_detecting_of(host).running
    plane = ControlPlane([host], parts=PlaneParts(prune_containers=runtime.prune))

    await plane.start()

    assert runtime.working_at_prune == [False]
    assert runtime.working()
    await host.close()


async def test_a_prune_the_runtime_fails_is_on_its_span_and_start_up_completes() -> None:
    runtime, traced = WitnessRuntime(), Traced()
    runtime.prune_failure = PRUNE_FAILURE
    host = habitat_host(runtime)
    parts = PlaneParts(prune_containers=runtime.prune, telemetry=traced.telemetry)
    plane = ControlPlane([host], parts=parts)

    await asyncio.wait_for(plane.start(), 5)

    assert plane.hosts == (host,)
    assert runtime.running == ["leftover", "gateway"]
    [span] = traced.spans(SpanName.HABITAT_PRUNE)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, PRUNE_FAILURE)
    assert span.parent is None
    await host.close()
