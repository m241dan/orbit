"""The run containers an orbit's previous run left: with habitats on, a control plane starting
removes every container labelled as a run of its own orbit through the runtime before any
workspace's work starts, keeping the gateway and other orbits' runs, and goes on starting when
the runtime fails it, the failure on an ``orbit.habitat.prune`` span. Each orbit's id is the same
each time it starts, and differs between kinds and state directories."""

import asyncio
import re
from collections.abc import Callable, Mapping

from opentelemetry.trace import StatusCode

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.containers import (
    STARTED_BY_LABEL,
    ContainerSpec,
    RunNetwork,
    label_run,
    name_orbit,
)
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.runner_networks import GATEWAY_LABEL
from orbit.agent.domain.turn_specs import TurnFacts, TurnSpecParts, build_turn_spec
from orbit.tracing import SpanName
from tests.agent_fakes import claims_done, habitat_detecting_of, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts
from tests.habitat_hosts import MIRROR, ON, TRACKED, tree_tracking
from tests.telemetry_helpers import Traced

WORKSPACE = "w1"
SERVE = name_orbit("serve", "/home/me/.local/state/orbit")
"""The orbit restarting."""

CHAT = name_orbit("chat", "/home/me/.local/state/orbit")
"""A chat's orbit, running beside it on the same runner."""


def turn_of(orbit_id: str) -> ContainerSpec:
    """The container of a coder's turn the orbit ``orbit_id`` started."""
    turn = TurnFacts(WORKSPACE, "7", "coder", "agent-3", orbit_id)
    return build_turn_spec(TurnSpecParts("sha256:slice", (), {}, turn, convert_megabytes(4096)))


LEFTOVER = turn_of(SERVE)
"""The container of a turn the restarting orbit's previous run left running."""

GATEWAY = ContainerSpec(
    image="localhost/orbit-gateway:latest",
    user="0:0",
    binds=(),
    env={},
    network=RunNetwork(WORKSPACE),
    memory=None,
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
        self.started = [("leftover", LEFTOVER), ("gateway", GATEWAY), ("chat", turn_of(CHAT))]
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


def test_run_containers_are_found_by_the_label_with_their_orbits_id() -> None:
    assert label_run(SERVE) == {STARTED_BY_LABEL: SERVE}


def test_an_orbits_id_is_the_same_each_time_it_starts() -> None:
    assert name_orbit("serve", "/state/a") == name_orbit("serve", "/state/a")


def test_orbits_of_other_kinds_or_state_directories_have_other_ids() -> None:
    ids = {name_orbit(kind, state) for kind in ("serve", "chat") for state in ("/a", "/b")}

    assert len(ids) == 4


def test_orbits_of_other_scopes_have_other_ids() -> None:
    ids = {name_orbit("chat", "/a", scope) for scope in (None, "/w/lock", "/v/lock")}

    assert len(ids) == 3


def test_a_scoped_orbits_id_holds_only_what_any_label_value_takes() -> None:
    assert re.fullmatch(r"chat-[0-9a-f]{16}", name_orbit("chat", "/state", "/ü \n=,.lock"))


def test_an_orbits_id_holds_only_what_any_label_value_takes() -> None:
    assert re.fullmatch(r"serve-[0-9a-f]{16}", name_orbit("serve", "/state/ünïcode \n=,"))


async def test_a_restart_removes_its_previous_runs_container_and_keeps_the_gateway() -> None:
    runtime = WitnessRuntime()
    host = habitat_host(runtime)
    parts = PlaneParts(prune_containers=runtime.prune, orbit_id=SERVE)
    plane = ControlPlane([host], parts=parts)

    await plane.start()

    assert runtime.prunes == [label_run(SERVE)]
    assert (runtime.stopped, runtime.running) == (["leftover"], ["gateway", "chat"])
    await host.close()


async def test_a_restart_removes_the_leftovers_before_any_workspace_starts_its_work() -> None:
    runtime = WitnessRuntime()
    host = habitat_host(runtime)
    runtime.working = lambda: habitat_detecting_of(host).running
    parts = PlaneParts(prune_containers=runtime.prune, orbit_id=SERVE)
    plane = ControlPlane([host], parts=parts)

    await plane.start()

    assert runtime.working_at_prune == [False]
    assert runtime.working()
    await host.close()


async def test_a_prune_the_runtime_fails_is_on_its_span_and_start_up_completes() -> None:
    runtime, traced = WitnessRuntime(), Traced()
    runtime.prune_failure = PRUNE_FAILURE
    host = habitat_host(runtime)
    parts = PlaneParts(prune_containers=runtime.prune, orbit_id=SERVE, telemetry=traced.telemetry)
    plane = ControlPlane([host], parts=parts)

    await asyncio.wait_for(plane.start(), 5)

    assert plane.hosts == (host,)
    assert runtime.running == ["leftover", "gateway", "chat"]
    [span] = traced.spans(SpanName.HABITAT_PRUNE)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, PRUNE_FAILURE)
    assert span.parent is None
    await host.close()
