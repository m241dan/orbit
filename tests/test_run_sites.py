"""A host's one run site, end to end: with habitats on, its turns', checks' and proofs'
containers carry the same orbit id and memory limit, and hold their images in one set; with
habitats off, there's no site and steps run on the host."""

import asyncio
from collections.abc import Sequence

from orbit.agent import WorkspaceHost
from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.domain.containers import STARTED_BY_LABEL, WORKSPACE_LABEL, ContainerSpec
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.step_images import DigestSteps
from orbit.agent.domain.turn_specs import TASK_LABEL
from orbit.protocol import TurnEndReason
from tests.agent_fakes import Call, PortedHost, board_of, checking, run, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeIdentityStates, PlacedSteps
from tests.habitat_hosts import LINT, MIRROR, ON, TRACKED, built, tree_tracking

WORKSPACE = "w1"
ORBIT_ID = "serve-1"
LIMITED = HabitatSettings(enabled=True, tools_image=ON.tools_image, memory_mb=2048)


async def no_uploads() -> str | None:
    """No uploads folder."""
    return None


async def checks_and_claims_done(call: Call) -> TurnEndReason:
    """A coder that fetches its task, runs Lint on its own, then claims the task done."""
    await call("get_task")
    await call("run_check", step=LINT.name)
    await call("complete_task", summary="Add a flag")
    return "completed"


def hosting(
    runtime: FakeBuildRuntime, steps: PlacedSteps, habitats: HabitatSettings
) -> WorkspaceHost:
    """The workspace ``w1``, served by the orbit :data:`ORBIT_ID` with ``habitats``, building
    with ``runtime`` and running its turns, played by a coder running Lint, and its checks,
    played by ``steps``, in containers of the same ``runtime`` while habitats are on."""
    slices = BootstrapSlices(runtime, habitats.tools_image, {WORKSPACE_LABEL: WORKSPACE})
    session, _, _ = session_for(
        checks_and_claims_done,
        tree=tree_tracking(*TRACKED),
        workspace_id=WORKSPACE,
        habitats=habitats,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), MIRROR),
        orbit_id=ORBIT_ID,
        verification=checking((LINT,), steps),
        host=PortedHost(),
        mounts=RunMounts(WORKSPACE, FakeCheckouts(), MIRROR, no_uploads),
        gateway=GatewayLink(runtime, "orbit", WORKSPACE),
        containers=TurnContainers(FakeIdentityStates(), slices, "localhost/orbit-bootstrap:l"),
    )
    return session


def count_turns(specs: Sequence[ContainerSpec]) -> int:
    """How many of ``specs`` are a task's turns' containers."""
    return sum(TASK_LABEL in spec.labels for spec in specs)


def run_site_of(session: WorkspaceHost) -> RunSite:
    """``session``'s run site.

    Fails the test if it has none."""
    site = session._run_site
    assert site is not None, "the session has no run site"
    return site


async def test_turn_check_and_proof_containers_share_the_hosts_orbit_id_and_memory_limit() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    session = hosting(runtime, steps, LIMITED)
    await built(session)
    proofs = list(runtime.started)

    await asyncio.wait_for(run(session), 10)

    later = [spec for _, spec in runtime.started[len(proofs) :]]
    assert [state.status for state in board_of(session).tasks] == ["completed"]
    assert (len(proofs), count_turns(later), len(later) - count_turns(later)) == (2, 1, 2)
    specs = [*(spec for _, spec in proofs), *later]
    assert {(spec.labels[STARTED_BY_LABEL], spec.memory) for spec in specs} == {
        (ORBIT_ID, convert_megabytes(2048))
    }
    await session.close()


async def test_a_digest_a_turn_holds_is_held_for_step_runs() -> None:
    session = hosting(FakeBuildRuntime(), PlacedSteps(), ON)

    with run_site_of(session).held.hold("sha256:turn"):
        assert session._images.held == {"sha256:turn"}
    await session.close()


async def test_a_digest_a_step_run_holds_is_held_for_turns() -> None:
    session = hosting(FakeBuildRuntime(), PlacedSteps(), ON)

    with session._images.hold_image(DigestSteps("sha256:steps")):
        assert run_site_of(session).held.held == {"sha256:steps"}
    await session.close()


async def test_with_habitats_off_there_is_no_run_site_and_steps_run_on_the_host() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    session = hosting(runtime, steps, HabitatSettings())

    await asyncio.wait_for(run(session), 10)

    assert session._run_site is None
    assert [step.name for step in steps.runs] == [LINT.name, LINT.name]
    assert runtime.started == []
    await session.close()
