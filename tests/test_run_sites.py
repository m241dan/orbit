import asyncio
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.egress_refusals import RunAddresses, record_refused_host
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.containers import STARTED_BY_LABEL, WORKSPACE_LABEL, ContainerSpec
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.step_images import DigestSteps
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.protocol import Settings, TaskSpec, TurnEndReason
from orbit.tracing import AttributeKey, SpanName
from tests.agent_fakes import Call, FakeHost, board_of, checking, find_no_uploads, run, session_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeIdentityStates, PlacedSteps
from tests.habitat_hosts import LINT, MIRROR, ON, TRACKED, built, tree_tracking
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

WORKSPACE = "w1"
ORBIT_ID = "serve-1"
LIMITED = HabitatSettings(tools_image=ON.tools_image, memory_mb=2048)


async def checks_and_claims_done(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("run_check", step=LINT.name)
    await call("complete_task", summary="Add a flag")
    return "completed"


def hosting(
    runtime: FakeBuildRuntime, steps: PlacedSteps, habitats: HabitatSettings, **options: Any
) -> WorkspaceHost:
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
        host=FakeHost(),
        mounts=RunMounts(WORKSPACE, FakeCheckouts(), MIRROR, find_no_uploads),
        gateway=GatewayLink(runtime, "orbit", WORKSPACE),
        containers=TurnContainers(FakeIdentityStates(), slices, "localhost/orbit-bootstrap:l"),
        **options,
    )
    return session


def count_turns(specs: Sequence[ContainerSpec]) -> int:
    return sum(TASK_LABEL in spec.labels for spec in specs)


def find_running_labels(
    runtime: FakeBuildRuntime, book: RunAddresses
) -> dict[str, Mapping[str, str]]:
    return {name: book.find(runtime.given_addresses[name]) for name in runtime.running}


async def while_checking[T](session: WorkspaceHost, steps: PlacedSteps, look: Callable[[], T]) -> T:
    """What ``look`` gives while the first check step of ``session``'s task runs, once the task has
    run."""
    proofs, steps.gate = len(steps.runs), asyncio.Event()
    running = asyncio.create_task(run(session))
    await eventually(lambda: len(steps.runs) > proofs, timeout=10)
    seen = look()
    steps.gate.set()
    await asyncio.wait_for(running, 10)
    return seen


def find_turn_address(runtime: FakeBuildRuntime) -> str:
    specs = dict(runtime.started)
    [turn] = [name for name in runtime.running if TASK_LABEL in specs[name].labels]
    return runtime.given_addresses[turn]


def run_site_of(session: WorkspaceHost) -> RunSite:
    """Fail the test if ``session`` has no run site."""
    site = session._run_site
    assert site is not None, "the session has no run site"
    return site


async def test_a_shell_turn_check_and_proof_containers_share_the_orbit_id_and_memory_limit() -> (
    None
):
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    session = hosting(runtime, steps, LIMITED)
    await built(session)
    proofs = list(runtime.started)

    shell = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))
    await asyncio.wait_for(run(session, shell), 10)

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


async def test_turn_and_step_containers_are_noted_in_the_hosts_address_book_while_they_run() -> (
    None
):
    runtime, steps, book = FakeBuildRuntime(), PlacedSteps(), RunAddresses()
    session = hosting(runtime, steps, ON, run_addresses=book)
    await built(session)

    labels = await while_checking(session, steps, lambda: find_running_labels(runtime, book))

    specs = dict(runtime.started)
    assert labels == {name: dict(specs[name].labels) for name in labels}
    [task] = board_of(session).tasks
    assert {(each.get(TASK_LABEL), each.get(ROLE_LABEL)) for each in labels.values()} == {
        (None, None),
        (task.id, "coder"),
    }
    assert {name: book.find(address) for name, address in runtime.given_addresses.items()} == {
        name: {} for name in runtime.given_addresses
    }
    await session.close()


async def test_a_refusal_from_a_running_turn_names_its_task_through_the_hosts_book() -> None:
    runtime, steps, book, traced = FakeBuildRuntime(), PlacedSteps(), RunAddresses(), Traced()
    session = hosting(runtime, steps, ON, run_addresses=book)
    await built(session)

    await while_checking(
        session,
        steps,
        lambda: record_refused_host(
            traced.telemetry, book, find_turn_address(runtime), "evil.example"
        ),
    )

    [task] = board_of(session).tasks
    [span] = traced.spans(SpanName.EGRESS_REFUSAL)
    attributes = dict(span.attributes or {})
    assert (attributes[AttributeKey.TASK_ID], attributes[AttributeKey.ROLE]) == (task.id, "coder")
    await session.close()
