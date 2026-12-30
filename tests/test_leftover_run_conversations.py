import asyncio
from dataclasses import replace
from pathlib import Path

from opentelemetry.trace import StatusCode

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.habitat_parts import HabitatParts
from orbit.agent.application.ports import IdentityStateFailed, IdentityStates
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.mounts import AGENT_IDENTITY
from orbit.agent.external.identity_homes import IdentityHomes
from orbit.tracing import SpanName
from tests.agent_fakes import NO_TREE, ROOMY_HABITAT, claims_done, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeIdentityStates
from tests.habitat_hosts import MIRROR, ON, TRACKED, tree_tracking
from tests.telemetry_helpers import Traced

WORKSPACE = "w1"

SERVE = "serve-1"

REMOVAL_FAILURE = "Couldn't remove the runs"


def build_host(identities: IdentityStates, workspace_id: str = WORKSPACE) -> WorkspaceHost:
    runtime = FakeBuildRuntime()
    session, _, _ = session_for(
        claims_done,
        tree=tree_tracking(*TRACKED),
        workspace_id=workspace_id,
        habitats=ON,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), MIRROR),
        gateway=GatewayLink(runtime, "orbit", workspace_id),
        containers=TurnContainers(
            identities, BootstrapSlices(runtime, ON.tools_image, {}), ON.bootstrap_image
        ),
    )
    return session


def prune_with(runtime: FakeBuildRuntime) -> HabitatParts:
    return replace(ROOMY_HABITAT, prune_containers=runtime.prune)


def build_parts(orbit_id: str) -> PlaneParts:
    return PlaneParts(habitat=prune_with(FakeBuildRuntime()), orbit_id=orbit_id)


def put_leftovers(identity_root: Path, orbit_id: str) -> tuple[Path, Path]:
    run = identity_root / "runs" / orbit_id / WORKSPACE / "agent-1" / "claude" / "projects"
    leftover = run / "turn"
    planned = identity_root / "conversations" / WORKSPACE / "planner" / "claude" / "projects" / "p"
    for path in (leftover, planned):
        path.parent.mkdir(parents=True)
        path.write_text("said")
    return leftover, planned


async def test_a_start_removes_its_own_orbits_run_conversations_before_any_session_opens(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    leftover, planned = put_leftovers(state / "homes" / AGENT_IDENTITY, SERVE)
    own_runs = state / "homes" / AGENT_IDENTITY / "runs" / SERVE
    host = build_host(IdentityHomes(state, tmp_path / "own"))
    opening = host.open_latest
    runs_at_opening: list[bool] = []

    async def open_latest() -> None:
        runs_at_opening.append(own_runs.exists())
        await opening()

    host.open_latest = open_latest  # type: ignore[method-assign]
    plane = ControlPlane([host], parts=build_parts(SERVE))

    await plane.start()

    assert runs_at_opening == [False]
    assert not leftover.exists()
    assert planned.read_text() == "said"
    await plane.close()


async def test_a_read_only_plane_removes_no_run_conversations(tmp_path: Path) -> None:
    state = tmp_path / "state"
    leftover, _ = put_leftovers(state / "homes" / AGENT_IDENTITY, SERVE)
    host = build_host(IdentityHomes(state, tmp_path / "own"))
    plane = ControlPlane([host], parts=PlaneParts(habitat=ROOMY_HABITAT, orbit_id=SERVE))

    await plane.start()

    assert leftover.read_text() == "said"
    await plane.close()


async def test_a_read_only_plane_removes_no_dead_chats_run_conversations() -> None:
    identities = FakeIdentityStates()
    plane = ControlPlane(
        [build_host(identities)], parts=PlaneParts(habitat=ROOMY_HABITAT, orbit_id=SERVE)
    )

    await plane.start()

    assert identities.removed_dead == []
    await plane.close()


async def test_a_dead_runs_removal_that_fails_is_on_the_run_conversations_span() -> None:
    identities, traced = FakeIdentityStates(), Traced()
    host = build_host(identities)
    plane = ControlPlane([host], parts=replace(build_parts(SERVE), telemetry=traced.telemetry))
    removing = identities.remove_dead_run_conversations

    async def fail(identity: str) -> None:
        await removing(identity)
        raise IdentityStateFailed(REMOVAL_FAILURE)

    identities.remove_dead_run_conversations = fail  # type: ignore[method-assign]

    await asyncio.wait_for(plane.start(), 5)

    assert plane.hosts == (host,)
    assert identities.removed_dead == [AGENT_IDENTITY]
    [span] = traced.spans(SpanName.HABITAT_RUN_CONVERSATIONS)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, REMOVAL_FAILURE)
    await plane.close()


async def test_a_start_removes_through_each_hosts_identity_states_once_skipping_hosts_without() -> (
    None
):
    first, second = FakeIdentityStates(), FakeIdentityStates()
    hosts = [
        build_host(first, "w1"),
        build_host(second, "w2"),
        build_host(first, "w3"),
        session_for(claims_done, tree=NO_TREE, workspace_id="w4")[0],
    ]
    assert hosts[3].identities is None
    plane = ControlPlane(hosts, parts=build_parts(SERVE))

    await plane.start()

    assert first.removed_all == [(AGENT_IDENTITY, SERVE)]
    assert second.removed_all == [(AGENT_IDENTITY, SERVE)]
    assert first.removed_dead == second.removed_dead == [AGENT_IDENTITY]
    await plane.close()


async def test_a_removal_that_fails_is_on_its_span_and_start_up_completes() -> None:
    identities, traced = FakeIdentityStates(), Traced()
    identities.removal_failure = REMOVAL_FAILURE
    host = build_host(identities)
    plane = ControlPlane([host], parts=replace(build_parts(SERVE), telemetry=traced.telemetry))

    await asyncio.wait_for(plane.start(), 5)

    assert plane.hosts == (host,)
    assert identities.removed_all == [(AGENT_IDENTITY, SERVE)]
    [span] = traced.spans(SpanName.HABITAT_RUN_CONVERSATIONS)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, REMOVAL_FAILURE)
    assert span.parent is None
    await plane.close()
