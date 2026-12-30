from dataclasses import replace
from pathlib import Path

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.mounts import AGENT_IDENTITY, RUNS_DIRECTORY, RunKey
from orbit.agent.external.identity_homes import IdentityHomes
from tests.agent_fakes import ROOMY_HABITAT, claims_done, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts
from tests.habitat_hosts import MIRROR, ON, TRACKED, tree_tracking

WORKSPACE = "w1"

HOLDING_ORBIT = "chat-holder"

KILLED_READER = "chat-killedreader"

RESTARTED_READER = "chat-newreader"


def build_host(identities: IdentityHomes) -> WorkspaceHost:
    runtime = FakeBuildRuntime()
    session, _, _ = session_for(
        claims_done,
        tree=tree_tracking(*TRACKED),
        workspace_id=WORKSPACE,
        habitats=ON,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), MIRROR),
        gateway=GatewayLink(runtime, "orbit", WORKSPACE),
        containers=TurnContainers(
            identities, BootstrapSlices(runtime, ON.tools_image, {}), ON.bootstrap_image
        ),
    )
    return session


async def start_and_close(plane: ControlPlane) -> None:
    await plane.start()
    await plane.close()


async def test_a_killed_read_only_chats_run_conversation_is_reclaimed_by_later_starts(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    runs = state / "homes" / AGENT_IDENTITY / RUNS_DIRECTORY
    leftover = runs / KILLED_READER / WORKSPACE / "agent-1" / "claude" / "projects" / "turn.jsonl"
    leftover.parent.mkdir(parents=True)
    leftover.write_text("transcript of a killed read-only chat's run")
    holding = ControlPlane(
        [build_host(IdentityHomes(state, tmp_path / "own"))],
        parts=PlaneParts(
            habitat=replace(ROOMY_HABITAT, prune_containers=FakeBuildRuntime().prune),
            orbit_id=HOLDING_ORBIT,
        ),
    )
    reading = ControlPlane(
        [build_host(IdentityHomes(state, tmp_path / "own"))],
        parts=PlaneParts(habitat=ROOMY_HABITAT, orbit_id=RESTARTED_READER),
    )

    await start_and_close(holding)
    await start_and_close(reading)

    assert not (runs / KILLED_READER).exists(), (
        "a killed read-only chat's run conversation is never deleted by any later start"
    )


async def test_a_live_read_only_chats_run_conversation_survives_a_pruning_orbits_start(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    live = IdentityHomes(state, tmp_path / "own")
    folder = Path(
        await live.prepare_run_conversation(
            AGENT_IDENTITY, "claude", RunKey(RESTARTED_READER, WORKSPACE, "agent-1")
        )
    )
    turn = folder / "projects" / "turn.jsonl"
    turn.write_text("said so far")
    holding = ControlPlane(
        [build_host(IdentityHomes(state, tmp_path / "own"))],
        parts=PlaneParts(
            habitat=replace(ROOMY_HABITAT, prune_containers=FakeBuildRuntime().prune),
            orbit_id=HOLDING_ORBIT,
        ),
    )

    await start_and_close(holding)

    assert turn.read_text() == "said so far"
