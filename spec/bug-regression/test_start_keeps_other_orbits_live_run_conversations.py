from dataclasses import replace
from pathlib import Path

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.mounts import AGENT_IDENTITY, RUNS_DIRECTORY
from orbit.agent.external.identity_homes import IdentityHomes
from tests.agent_fakes import ROOMY_HABITAT, claims_done, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts
from tests.habitat_hosts import MIRROR, ON, TRACKED, tree_tracking

STARTING_WORKSPACE = "x1"

SERVED_WORKSPACE = "w1"

SERVING_ORBIT = "serve-1"

STARTING_ORBIT = "chat-1"


def build_host(identities: IdentityHomes) -> WorkspaceHost:
    runtime = FakeBuildRuntime()
    session, _, _ = session_for(
        claims_done,
        tree=tree_tracking(*TRACKED),
        workspace_id=STARTING_WORKSPACE,
        habitats=ON,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), MIRROR),
        gateway=GatewayLink(runtime, "orbit", STARTING_WORKSPACE),
        containers=TurnContainers(
            identities, BootstrapSlices(runtime, ON.tools_image, {}), ON.bootstrap_image
        ),
    )
    return session


async def test_a_second_orbit_starting_keeps_a_running_orbits_live_run_conversation(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    live = (
        state
        / "homes"
        / AGENT_IDENTITY
        / RUNS_DIRECTORY
        / SERVING_ORBIT
        / SERVED_WORKSPACE
        / "agent-3"
        / "claude"
    )
    turn = live / "projects" / "turn.jsonl"
    turn.parent.mkdir(parents=True)
    turn.write_text("said so far")
    plane = ControlPlane(
        [build_host(IdentityHomes(state, tmp_path / "own"))],
        parts=PlaneParts(
            habitat=replace(ROOMY_HABITAT, prune_containers=FakeBuildRuntime().prune),
            orbit_id=STARTING_ORBIT,
        ),
    )

    await plane.start()
    await plane.close()

    assert turn.exists(), "another orbit's start removed a live run's conversation"
    assert turn.read_text() == "said so far"
