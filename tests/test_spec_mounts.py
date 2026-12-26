from datetime import UTC, datetime

from orbit.agent.application.ports import Merge
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.turn_specs import ROLE_LABEL
from orbit.protocol import CODER, ActivateSession, RunTasks, TaskSpec, TaskState, TurnEndReason
from tests.agent_fakes import Call, FakeTree, board_of, checking, send, session_for
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import LINT
from tests.session_builders import opened, saved, store_with
from tests.waiting import eventually

SESSION = "auth"
TEST_FILE = "spec/bug-regression/test_parse.py"
PROOF = Proof(
    session_id=SESSION,
    review="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="Why.",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
    task="5",
)
CHECKOUT_BIND = BindMount(FakeTree.path, FakeTree.path, "writable")
SPEC_BIND = BindMount(
    "/state/checkouts/unregistered/spec-copy-1", f"{FakeTree.path}/spec", "read-only"
)


async def completes(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="Fixed")
    return "completed"


def coder_spec(runtime: FakeBuildRuntime) -> ContainerSpec:
    [spec] = [spec for _, spec in runtime.started if spec.labels.get(ROLE_LABEL) == CODER]
    return spec


def step_specs(runtime: FakeBuildRuntime) -> list[ContainerSpec]:
    return [spec for _, spec in runtime.started if ROLE_LABEL not in spec.labels]


async def run_fix(carried: bool) -> tuple[FakeBuildRuntime, FakeTree]:
    store = store_with(saved(SESSION, TaskState(id="5", task=TaskSpec(prompt="Fix the crash."))))
    if carried:
        await store.save_proof(PROOF)
    runtime, tree = FakeBuildRuntime(), FakeTree(Merge("rebased"), Merge("merged"))
    session, _, _ = session_for(
        completes,
        tree=tree,
        habitat_runtime=runtime,
        verification=checking((LINT,), PlacedSteps()),
        store=store,
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status == "completed")
    await session.close()
    return runtime, tree


async def test_a_coder_carrying_a_proof_mounts_orbits_copy_after_its_checkout() -> None:
    runtime, _ = await run_fix(carried=True)

    binds = coder_spec(runtime).binds
    assert binds.index(CHECKOUT_BIND) < binds.index(SPEC_BIND)


async def test_a_coder_carrying_a_proof_verifies_and_rechecks_against_orbits_copy() -> None:
    runtime, _ = await run_fix(carried=True)

    steps = step_specs(runtime)
    assert len(steps) == 2
    assert all(SPEC_BIND in step.binds for step in steps)


async def test_a_coder_without_proofs_or_a_spec_folder_mounts_no_copy() -> None:
    runtime, _ = await run_fix(carried=False)

    binds = [coder_spec(runtime).binds, *(step.binds for step in step_specs(runtime))]
    assert not [bind for each in binds for bind in each if bind.target.endswith("/spec")]
