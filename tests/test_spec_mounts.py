import posixpath
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Merge
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.config import load_config
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.mounts import THROWAWAY_COPY_ROLES, SpecMount, find_spec_binds
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.roles import Role, Workspace
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.agent.domain.turn_specs import ROLE_LABEL
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import (
    AGENT_FAILED,
    CODER,
    PLANNER,
    REVIEWER,
    ActivateSession,
    ErrorOccurred,
    Event,
    RunTasks,
    SendMessage,
    TaskSpec,
    TaskState,
    TurnEndReason,
    TurnFinished,
)
from tests.agent_fakes import (
    ROLES,
    Call,
    FakeStore,
    FakeTree,
    board_of,
    chats,
    checking,
    claims_done,
    greeted,
    send,
    session_for,
    settle,
    sole,
    start,
    suggests,
    until_idle,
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
PROOF_STEP = "Proof F1 of batch-1"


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
    """Every step passes but the fourth, the recheck's own check after the proof it runs again."""

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        return StepFailed("1 lint error") if len(self.runs) == 4 else outcome


def move_base_on_rebase(tree: FakeTree) -> None:
    """The rebase moves the base to one whose spec folder holds a test the run's base lacks."""
    tree.rebased_bases = [MOVED]
    tree.tracked[MOVED] = [*tree.tracked.get(tree.base, []), MARKER, NEW_TEST]
    tree.files[MOVED, MARKER] = "[bug-regression]\n"
    tree.files[MOVED, NEW_TEST] = "def test_new():\n    assert new()\n"


def find_moved_base(tree: FakeTree) -> tuple[TrackedFile, ...]:
    return tuple(
        TrackedFile(path, "file", tree.files[MOVED, path].encode()) for path in (MARKER, NEW_TEST)
    )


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

    proof, verification, recheck_proof, recheck = step_specs(fix.runtime)
    assert SPEC_BIND in proof.binds
    assert SPEC_BIND in verification.binds
    assert RECHECK_BIND in recheck_proof.binds
    assert RECHECK_BIND in recheck.binds
    assert SPEC_BIND not in recheck.binds


async def test_a_recheck_after_a_rebase_runs_the_proofs_again_before_the_task_checks() -> None:
    fix = await run_fix(carried=True)

    assert [run.name for run in fix.steps.runs] == [PROOF_STEP, LINT.name, PROOF_STEP, LINT.name]


async def test_a_recheck_after_a_rebase_reads_the_new_bases_spec_folder_and_the_proofs() -> None:
    fix = Fix(PlacedSteps())
    move_base_on_rebase(fix.tree)

    await run_fix(carried=True, fix=fix)

    assert fix.written == [
        (SPEC_BIND.source, SpecMount("spec", PROOF.files, "excluded")),
        (
            RECHECK_COPY,
            SpecMount("spec", PROOF.files, "tracked", find_moved_base(fix.tree)),
        ),
    ]
    *_, recheck = step_specs(fix.runtime)
    assert RECHECK_BIND in recheck.binds


async def test_a_rechecks_copy_is_dropped_once_the_recheck_passes() -> None:
    fix = await run_fix(carried=True)

    assert RECHECK_COPY in fix.checkouts.dropped


async def test_a_rechecks_copy_is_dropped_once_the_recheck_fails() -> None:
    fix = await run_fix(carried=True, fix=Fix(FailingRecheck(), 0), ending="unverified")

    *_, recheck = step_specs(fix.runtime)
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
        SpecMount("spec", PROOF.files, "tracked", find_moved_base(tree)),
    )
    assert [spec for spec in step_specs(fix.runtime) if RECHECK_BIND in spec.binds]
    assert RECHECK_COPY in fix.checkouts.dropped


def conversing_in(workspace: Workspace, role: str = "architect") -> dict[str, Role]:
    conversational = ROLES[PLANNER].model_copy(update={"workspace": workspace, "lane": "design"})
    return {**ROLES, role: conversational}


class Conversing:
    """A session whose conversational ``role`` works in ``workspace`` on a base tracking a spec
    folder, its containers started in :attr:`runtime`."""

    def __init__(self, workspace: Workspace, role: str = "architect") -> None:
        self.role, self.runtime, tree = role, FakeBuildRuntime(), FakeTree()
        tree.tracked[tree.base] = [MARKER]
        tree.files[tree.base, MARKER] = "[bug-regression]\n"
        self.session, _, self.launcher = session_for(
            roles=conversing_in(workspace, role),
            tree=tree,
            habitat_runtime=self.runtime,
            habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        )

    async def say(self) -> list[Event]:
        self.launcher.planner_turns.append(chats)
        await send(self.session, SendMessage(agent=self.role, text="Design."))
        return await until_idle(self.session, None)

    def specs(self) -> list[ContainerSpec]:
        return [
            spec for _, spec in self.runtime.started if spec.labels.get(ROLE_LABEL) == self.role
        ]


async def converse_on_a_spec_base(workspace: Workspace, role: str = "architect") -> ContainerSpec:
    conversing = Conversing(workspace, role)
    await conversing.say()
    await conversing.session.close()
    [spec] = conversing.specs()
    return spec


@pytest.mark.parametrize("workspace", ["worktree", "copy"])
async def test_a_conversational_role_with_a_writable_checkout_mounts_orbits_copy_over_its_spec(
    workspace: Workspace,
) -> None:
    spec = await converse_on_a_spec_base(workspace)

    [copy] = find_spec_binds(spec.binds)
    checkout, folder = posixpath.split(copy.target)
    assert BindMount(checkout, checkout, "writable") in spec.binds
    assert (folder, copy.mode) == ("spec", "read-only")


@pytest.mark.parametrize("role", sorted(THROWAWAY_COPY_ROLES))
async def test_a_conversational_role_named_for_a_throwaway_copy_mounts_no_copy(role: str) -> None:
    spec = await converse_on_a_spec_base("copy", role)

    assert find_spec_binds(spec.binds) == ()


@pytest.mark.parametrize("workspace", ["snapshot", "checkout", "none"])
async def test_a_conversational_role_without_a_writable_checkout_mounts_no_copy(
    workspace: Workspace,
) -> None:
    spec = await converse_on_a_spec_base(workspace)

    assert find_spec_binds(spec.binds) == ()


async def test_a_conversational_turn_whose_copy_cant_be_written_fails_and_the_next_retries() -> (
    None
):
    conversing = Conversing("copy")
    copies = Fix(PlacedSteps()).copies(conversing.session)
    copies.failure = "disk full"
    events = await conversing.say()
    copies.failure = None
    await conversing.say()
    await conversing.session.close()

    assert [(e.code, e.message) for e in events if isinstance(e, ErrorOccurred)] == [
        (AGENT_FAILED, "disk full")
    ]
    assert sole(events, TurnFinished).reason == "error"
    [spec] = conversing.specs()
    assert len(find_spec_binds(spec.binds)) == 1


AUDITOR = "auditor"


def specs_of(runtime: FakeBuildRuntime, role: str) -> list[ContainerSpec]:
    return [spec for _, spec in runtime.started if spec.labels.get(ROLE_LABEL) == role]


def assert_copy_over_checkout_spec(spec: ContainerSpec) -> BindMount:
    [copy] = find_spec_binds(spec.binds)
    checkout, folder = posixpath.split(copy.target)
    assert BindMount(checkout, checkout, "writable") in spec.binds
    assert (folder, copy.mode) == ("spec", "read-only")
    return copy


async def run_in_own_lane() -> tuple[ContainerSpec, list[tuple[str, SpecMount]]]:
    auditing = ROLES[CODER].model_copy(
        update={"verify": False, "lane": "audits", "workspace": "copy"}
    )
    store = store_with(
        saved(SESSION, TaskState(id="5", task=TaskSpec(prompt="Audit it.", role=AUDITOR)))
    )
    await store.save_proof(PROOF)
    fix = Fix(PlacedSteps())
    session, _, _ = session_for(
        completes,
        roles={**ROLES, AUDITOR: auditing},
        tree=fix.tree,
        habitat_runtime=fix.runtime,
        habitat_checkouts=HabitatCheckouts(fix.checkouts, LOCAL_MIRROR),
        store=store,
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status == "completed")
    written = list(fix.copies(session).written)
    await session.close()
    [spec] = specs_of(fix.runtime, AUDITOR)
    return spec, written


async def test_a_copy_role_in_its_own_lane_carrying_a_proof_mounts_orbits_copy_holding_it() -> None:
    spec, written = await run_in_own_lane()

    copy = assert_copy_over_checkout_spec(spec)
    assert written == [(copy.source, SpecMount("spec", PROOF.files, "excluded"))]


COPYING_REVIEWER = load_config({"roles": {REVIEWER: {"workspace": "copy"}}}, ROLES).roles
REVIEWED = "c1"


async def test_a_copy_reviewer_of_a_commit_tracking_a_spec_folder_mounts_orbits_copy() -> None:
    fix = Fix(PlacedSteps())
    fix.tree.files[REVIEWED, MARKER] = "[bug-regression]\n"
    session, _, _ = session_for(
        claims_done,
        reviewers=(suggests(),),
        review=True,
        roles=COPYING_REVIEWER,
        tree=fix.tree,
        verification=checking((LINT,), fix.steps),
        habitat_runtime=fix.runtime,
        habitat_checkouts=HabitatCheckouts(fix.checkouts, LOCAL_MIRROR),
    )
    fix.tree.tracked[REVIEWED] = [*fix.tree.tracked[fix.tree.base], MARKER]
    await start(session)
    await settle(session)
    written = list(fix.copies(session).written)
    await session.close()

    [spec] = specs_of(fix.runtime, REVIEWER)
    copy = assert_copy_over_checkout_spec(spec)
    assert written == [
        (copy.source, SpecMount("spec", {}, "tracked", find_reviewed_spec(fix.tree)))
    ]


def find_reviewed_spec(tree: FakeTree) -> tuple[TrackedFile, ...]:
    return (TrackedFile(MARKER, "file", tree.files[REVIEWED, MARKER].encode()),)
