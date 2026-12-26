from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Merge
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.mounts import SpecMount
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.turn_specs import ROLE_LABEL
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import CODER, ActivateSession, RunTasks, TaskSpec, TaskState, TurnEndReason
from tests.agent_fakes import (
    Call,
    FakeStore,
    FakeTree,
    board_of,
    checking,
    claims_done,
    greeted,
    send,
    session_for,
    start,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, FakeSpecCopies, PlacedSteps
from tests.habitat_hosts import LINT
from tests.habitat_path import LOCAL_MIRROR
from tests.merge_hold_helpers import (
    FAILED,
    NO_REVIEW,
    STRESS,
    LandingTree,
    SetSteps,
    list_waiting_to_merge,
    parts_of,
    status,
)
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
RECHECK_COPY = "/state/checkouts/unregistered/spec-copy-2"
RECHECK_BIND = BindMount(RECHECK_COPY, f"{FakeTree.path}/spec", "read-only")
MARKER = "spec/orbit.toml"
NEW_TEST = "spec/bug-regression/test_new.py"
MOVED = "moved"


async def completes(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="Fixed")
    return "completed"


def coder_spec(runtime: FakeBuildRuntime) -> ContainerSpec:
    [spec] = [spec for _, spec in runtime.started if spec.labels.get(ROLE_LABEL) == CODER]
    return spec


def step_specs(runtime: FakeBuildRuntime) -> list[ContainerSpec]:
    return [spec for _, spec in runtime.started if ROLE_LABEL not in spec.labels]


class FailingRecheck(PlacedSteps):
    """Every step passes but the second, the recheck after a rebase."""

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        return StepFailed("1 lint error") if len(self.runs) == 2 else outcome


def move_base_on_rebase(tree: FakeTree) -> None:
    """The rebase moves the base to one whose spec folder holds a test the run's base lacks."""
    tree.rebased_bases = [MOVED]
    tree.tracked[MOVED] = [*tree.tracked.get(tree.base, []), MARKER, NEW_TEST]
    tree.files[MOVED, MARKER] = "[bug-regression]\n"
    tree.files[MOVED, NEW_TEST] = "def test_new():\n    assert new()\n"


class Fix:
    def __init__(self, steps: PlacedSteps, fallback_fixes: int = 3) -> None:
        self.fallback_fixes = fallback_fixes
        self.runtime, self.tree = FakeBuildRuntime(), FakeTree(Merge("rebased"), Merge("merged"))
        self.checkouts = FakeCheckouts()
        self.steps = steps
        self.written: list[tuple[str, SpecMount]] = []

    def copies(self, session: WorkspaceHost) -> FakeSpecCopies:
        mounts = session.agents.mounts
        assert mounts is not None
        copies = mounts._spec_copies
        assert isinstance(copies, FakeSpecCopies)
        return copies


async def run_fix(carried: bool, fix: Fix | None = None, ending: str = "completed") -> Fix:
    store = store_with(saved(SESSION, TaskState(id="5", task=TaskSpec(prompt="Fix the crash."))))
    if carried:
        await store.save_proof(PROOF)
    fix = fix or Fix(PlacedSteps())
    session, _, _ = session_for(
        completes,
        tree=fix.tree,
        habitat_runtime=fix.runtime,
        habitat_checkouts=HabitatCheckouts(fix.checkouts, LOCAL_MIRROR),
        verification=checking((LINT,), fix.steps, fallback_fixes=fix.fallback_fixes),
        store=store,
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status == ending)
    fix.written = list(fix.copies(session).written)
    await session.close()
    return fix


async def test_a_coder_carrying_a_proof_mounts_orbits_copy_after_its_checkout() -> None:
    fix = await run_fix(carried=True)

    binds = coder_spec(fix.runtime).binds
    assert binds.index(CHECKOUT_BIND) < binds.index(SPEC_BIND)


async def test_a_coder_carrying_a_proof_verifies_and_rechecks_against_orbits_copy() -> None:
    fix = await run_fix(carried=True)

    verification, recheck = step_specs(fix.runtime)
    assert SPEC_BIND in verification.binds
    assert RECHECK_BIND in recheck.binds
    assert SPEC_BIND not in recheck.binds


async def test_a_recheck_after_a_rebase_reads_the_new_bases_spec_folder_and_the_proofs() -> None:
    fix = Fix(PlacedSteps())
    move_base_on_rebase(fix.tree)

    await run_fix(carried=True, fix=fix)

    assert fix.written == [
        (SPEC_BIND.source, SpecMount("spec", PROOF.files)),
        (
            RECHECK_COPY,
            SpecMount(
                "spec",
                {
                    MARKER: fix.tree.files[MOVED, MARKER],
                    NEW_TEST: fix.tree.files[MOVED, NEW_TEST],
                    **PROOF.files,
                },
            ),
        ),
    ]
    _, recheck = step_specs(fix.runtime)
    assert RECHECK_BIND in recheck.binds


async def test_a_rechecks_copy_is_dropped_once_the_recheck_passes() -> None:
    fix = await run_fix(carried=True)

    assert RECHECK_COPY in fix.checkouts.dropped


async def test_a_rechecks_copy_is_dropped_once_the_recheck_fails() -> None:
    fix = await run_fix(carried=True, fix=Fix(FailingRecheck(), 0), ending="unverified")

    _, recheck = step_specs(fix.runtime)
    assert RECHECK_BIND in recheck.binds
    assert fix.checkouts.workrooms == [SPEC_BIND.source, RECHECK_COPY]
    assert RECHECK_COPY in fix.checkouts.dropped


async def test_a_coder_without_proofs_or_a_spec_folder_mounts_no_copy() -> None:
    fix = await run_fix(carried=False)

    binds = [coder_spec(fix.runtime).binds, *(step.binds for step in step_specs(fix.runtime))]
    assert not [bind for each in binds for bind in each if bind.target.endswith("/spec")]


async def test_held_back_work_carrying_a_proof_rechecks_against_a_copy_of_the_new_base() -> None:
    store = FakeStore()
    store.holds = (Hold("stress", "base", "Stress tests", FAILED, 1),)
    await store.save_proof(replace(PROOF, session_id="session-1", task="1"))
    fix = Fix(PlacedSteps())
    tree = LandingTree(Merge("rebased"))
    session, _, _ = session_for(
        claims_done,
        tree=tree,
        habitat_runtime=fix.runtime,
        habitat_checkouts=HabitatCheckouts(fix.checkouts, LOCAL_MIRROR),
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        store=store,
        triggers=NO_REVIEW,
    )
    move_base_on_rebase(tree)
    await greeted(session)
    sets, holds = parts_of(session)
    await eventually(lambda: holds.held)
    await start(session, "Add A.")
    await eventually(lambda: status(session, "1")() == "completed")
    sets.run("stress", "nightly")
    await eventually(lambda: list_waiting_to_merge(session) == () and tree.base != MOVED)
    written = fix.copies(session).written
    await session.close()

    assert written[-1] == (
        RECHECK_COPY,
        SpecMount(
            "spec",
            {
                MARKER: tree.files[MOVED, MARKER],
                NEW_TEST: tree.files[MOVED, NEW_TEST],
                **PROOF.files,
            },
        ),
    )
    assert [spec for spec in step_specs(fix.runtime) if RECHECK_BIND in spec.binds]
    assert RECHECK_COPY in fix.checkouts.dropped
