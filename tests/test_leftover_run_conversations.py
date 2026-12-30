import asyncio
from pathlib import Path

from opentelemetry.trace import StatusCode

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import IdentityStates
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.external.identity_homes import IdentityHomes
from orbit.tracing import SpanName
from tests.agent_fakes import ROOMY_HABITAT, claims_done, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeIdentityStates
from tests.habitat_hosts import MIRROR, ON, TRACKED, tree_tracking
from tests.telemetry_helpers import Traced

WORKSPACE = "w1"

REMOVAL_FAILURE = "Couldn't remove the runs"


def build_host(identities: IdentityStates) -> WorkspaceHost:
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


def put_leftovers(identity_root: Path) -> tuple[Path, Path]:
    leftover = identity_root / "runs" / WORKSPACE / "agent-1" / "claude" / "projects" / "turn"
    planned = identity_root / "conversations" / WORKSPACE / "planner" / "claude" / "projects" / "p"
    for path in (leftover, planned):
        path.parent.mkdir(parents=True)
        path.write_text("said")
    return leftover, planned


async def test_a_start_removes_every_runs_conversation_before_any_session_opens(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    leftover, planned = put_leftovers(state / "homes" / "orbit-agent")
    host = build_host(IdentityHomes(state, tmp_path / "own"))
    opening = host.open_latest
    runs_at_opening: list[bool] = []

    async def open_latest() -> None:
        runs_at_opening.append((state / "homes" / "orbit-agent" / "runs").exists())
        await opening()

    host.open_latest = open_latest  # type: ignore[method-assign]
    plane = ControlPlane([host], parts=PlaneParts(habitat=ROOMY_HABITAT))

    await plane.start()

    assert runs_at_opening == [False]
    assert not leftover.exists()
    assert planned.read_text() == "said"
    await plane.close()


async def test_a_removal_that_fails_is_on_its_span_and_start_up_completes() -> None:
    identities, traced = FakeIdentityStates(), Traced()
    identities.removal_failure = REMOVAL_FAILURE
    host = build_host(identities)
    plane = ControlPlane(
        [host], parts=PlaneParts(habitat=ROOMY_HABITAT, telemetry=traced.telemetry)
    )

    await asyncio.wait_for(plane.start(), 5)

    assert plane.hosts == (host,)
    assert identities.removed_all == ["orbit-agent"]
    [span] = traced.spans(SpanName.HABITAT_RUN_CONVERSATIONS)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, REMOVAL_FAILURE)
    assert span.parent is None
    await plane.close()
