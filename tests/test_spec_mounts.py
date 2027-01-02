import posixpath
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Merge
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.config import load_config
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.merge_holds import Hold, set_fix_prompt
from orbit.agent.domain.mounts import THROWAWAY_COPY_ROLES, SpecMount, find_spec_binds
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.roles import Role, Workspace
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.agent.domain.tools import APPEAL_SPEC
from orbit.agent.domain.turn_specs import ROLE_LABEL
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.execution import ignore_change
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
    TaskMerged,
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
    Script,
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
    work_lane_of,
)
from tests.habitat_fakes import (
    FakeBuildRuntime,
    FakeCheckouts,
    FakeSpecCopies,
    PlacedSteps,
    UnprovenAtBase,
)
from tests.habitat_hosts import LINT
from tests.habitat_path import LOCAL_MIRROR
from tests.merge_hold_helpers import (
    FAILED,
    NO_REVIEW,
    STRESS,
    LandingTree,
    Seen,
    SetSteps,
    list_waiting_to_merge,
    parts_of,
)
from tests.session_builders import opened, saved, store_with
from tests.waiting import eventually

SESSION = "auth"
TEST_FILE = "spec/bug-regression/test_parse.py"
PROOF = Proof(
    session_id=SESSION,
    batch="batch-1",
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


class BreakingTree(FakeTree):
    """A tree each rebase of which calls :attr:`breaking` once it's done."""

    def __init__(self, *merges: Merge) -> None:
        super().__init__(*merges)
        self.breaking: Callable[[], None] = ignore_change

    async def integrate(self) -> Merge:
        merge = await super().integrate()
        if merge.result == "rebased":
            self.breaking()
        return merge


Breaking = Callable[[WorkspaceHost, FakeStore], None]


class Fix:
    def __init__(
        self, steps: PlacedSteps, fallback_fixes: int = 3, breaking: Breaking = ignore_change
    ) -> None:
        self.fallback_fixes = fallback_fixes
        self.runtime = FakeBuildRuntime()
        self.tree = BreakingTree(Merge("rebased"), Merge("merged"))
        self.breaking = breaking
        self.checkouts = FakeCheckouts()
        self.steps = steps
        self.written: list[tuple[str, SpecMount]] = []
        self.tasks: list[TaskState] = []

    @staticmethod
    def copies(session: WorkspaceHost) -> FakeSpecCopies:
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
        verification=checking(
            (LINT,), UnprovenAtBase(fix.steps), fallback_fixes=fix.fallback_fixes
        ),
        store=store,
    )
    fix.tree.breaking = lambda: fix.breaking(session, store)
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status == ending)
    fix.written = list(fix.copies(session).written)
    fix.tasks = list(board_of(session).tasks)
    await session.close()
    return fix


async def test_a_coder_carrying_a_proof_mounts_orbits_copy_after_its_checkout() -> None:
    fix = await run_fix(carried=True)

    binds = coder_spec(fix.runtime).binds
    assert binds.index(CHECKOUT_BIND) < binds.index(SPEC_BIND)


async def test_a_coder_carrying_a_proof_verifies_and_rechecks_against_orbits_copy() -> None:
    fix = await run_fix(carried=True)

    prerun, proof, verification, recheck_proof, recheck = step_specs(fix.runtime)
    assert SPEC_BIND in prerun.binds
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


def fail_copies(session: WorkspaceHost, store: FakeStore) -> None:
    Fix.copies(session).failure = "disk full"


def fail_proofs(session: WorkspaceHost, store: FakeStore) -> None:
    store.proof_task_store_failure = "disk full"


def assert_unmade_recheck(reason: str) -> None:
    assert reason.startswith("Orbit couldn't make its copy of the spec folder for the recheck")
    assert "disk full" in reason
    assert FakeTree.branch in reason


async def test_a_task_whose_recheck_copy_cant_be_written_ends_unverified_with_its_work_kept() -> (
    None
):
    fix = await run_fix(True, Fix(PlacedSteps(), breaking=fail_copies), ending="unverified")

    [task] = fix.tasks
    assert_unmade_recheck(task.reason)
    assert [run.name for run in fix.steps.runs] == [PROOF_STEP, LINT.name]
    assert fix.tree.commits
    assert RECHECK_COPY in fix.checkouts.dropped


async def test_a_task_whose_proofs_cant_be_read_for_its_recheck_ends_unverified() -> None:
    fix = await run_fix(True, Fix(PlacedSteps(), breaking=fail_proofs), ending="unverified")

    [task] = fix.tasks
    assert_unmade_recheck(task.reason)
    assert [run.name for run in fix.steps.runs] == [PROOF_STEP, LINT.name]
    assert fix.tree.commits


async def test_a_coder_without_proofs_or_a_spec_folder_mounts_no_copy() -> None:
    fix = await run_fix(carried=False)

    binds = [coder_spec(fix.runtime).binds, *(step.binds for step in step_specs(fix.runtime))]
    assert not [bind for each in binds for bind in each if bind.target.endswith("/spec")]


HOLD = Hold("stress", "base", "Stress tests", FAILED, 1)
OTHER_TEST = "spec/bug-regression/test_other.py"


def carried_by(task_id: str, path: str) -> Proof:
    files = {path: f"def test_{task_id}():\n    assert parse('{task_id}') == 3\n"}
    command = ("uv", "run", "pytest", path)
    return replace(PROOF, session_id="session-1", task=task_id, files=files, command=command)


class HeldBack:
    """A session whose merges are held by a failed ``stress`` set, its coder's tasks completing
    and landing on a base each rebase moves, carrying ``proofs``."""

    def __init__(self, tasks: int, *proofs: Proof) -> None:
        self.store, self.fix = FakeStore(), Fix(PlacedSteps())
        self.store.holds = (HOLD,)
        self.proofs = proofs
        self.tree = LandingTree(Merge("rebased"))
        self.steps = SetSteps(stress=[True])
        self.session, _, _ = session_for(
            *(claims_done,) * tasks,
            tree=self.tree,
            habitat_runtime=self.fix.runtime,
            habitat_checkouts=HabitatCheckouts(self.fix.checkouts, LOCAL_MIRROR),
            verification=checking((LINT,), UnprovenAtBase(self.steps)),
            sets=(STRESS,),
            store=self.store,
            triggers=NO_REVIEW,
        )
        move_base_on_rebase(self.tree)

    async def hold(self, *prompts: str) -> None:
        for proof in self.proofs:
            await self.store.save_proof(proof)
        await greeted(self.session)
        _, holds = parts_of(self.session)
        await eventually(lambda: holds.held)
        await start(self.session, *prompts)
        await eventually(lambda: list_waiting_to_merge(self.session) == ("1", "2")[: len(prompts)])

    async def land(self, *prompts: str) -> SpecMount:
        await start(self.session, *prompts)
        await eventually(
            lambda: list_waiting_to_merge(self.session) == () and self.tree.base != MOVED
        )
        written = self.fix.copies(self.session).written
        await self.session.close()
        copy, mount = written[-1]
        bind = BindMount(copy, f"{FakeTree.path}/spec", "read-only")
        assert [spec for spec in step_specs(self.fix.runtime) if bind in spec.binds]
        assert copy in self.fix.checkouts.dropped
        return mount


async def test_held_back_work_carrying_a_proof_rechecks_against_a_copy_of_the_new_base() -> None:
    held = HeldBack(1, carried_by("1", TEST_FILE))
    await held.hold("Add A.")
    parts_of(held.session)[0].run("stress", "nightly")

    mount = await held.land()

    assert mount == SpecMount(
        "spec", carried_by("1", TEST_FILE).files, "tracked", find_moved_base(held.tree)
    )


async def test_held_back_tasks_landing_together_recheck_with_every_tasks_proof() -> None:
    held = HeldBack(2, carried_by("1", TEST_FILE), carried_by("2", OTHER_TEST))
    await held.hold("Add A.", "Add B.")
    parts_of(held.session)[0].run("stress", "nightly")

    mount = await held.land()

    assert mount.files == {**carried_by("1", TEST_FILE).files, **carried_by("2", OTHER_TEST).files}


async def test_a_fix_landing_over_held_back_work_rechecks_with_both_tasks_proofs() -> None:
    held = HeldBack(2, carried_by("1", TEST_FILE), carried_by("2", OTHER_TEST))
    await held.hold("Add A.")

    mount = await held.land(set_fix_prompt(HOLD, None, FAILED))

    assert mount.files == {**carried_by("1", TEST_FILE).files, **carried_by("2", OTHER_TEST).files}


async def test_a_fix_landing_alone_over_refused_held_back_work_rechecks_with_its_own_proof() -> (
    None
):
    held = HeldBack(2, carried_by("1", TEST_FILE), carried_by("2", OTHER_TEST))
    await held.hold("Add A.")
    held.tree.changed = {held.tree.base: ["Dockerfile", "src/a.py"], "c1": ["src/b.py"]}
    proven = held.steps.commands.count(carried_by("1", TEST_FILE).command)

    mount = await held.land(set_fix_prompt(HOLD, None, FAILED))

    assert board_of(held.session).get("1").merge == "blocked"
    assert mount.files == carried_by("2", OTHER_TEST).files
    assert held.steps.commands.count(carried_by("1", TEST_FILE).command) == proven
    assert carried_by("2", OTHER_TEST).command in held.steps.commands


@pytest.mark.parametrize("breaking", [fail_copies, fail_proofs], ids=["copy", "proofs"])
async def test_held_back_work_whose_recheck_cant_be_made_is_reported_and_no_longer_waits(
    breaking: Breaking,
) -> None:
    held = HeldBack(1, carried_by("1", TEST_FILE))
    await held.hold("Add A.")
    breaking(held.session, held.store)
    seen = Seen(held.session)
    parts_of(held.session)[0].run("stress", "nightly")

    await eventually(lambda: [event for event in seen.events if isinstance(event, TaskMerged)])
    [merge] = [event for event in seen.events if isinstance(event, TaskMerged)]
    seen.close()
    assert list_waiting_to_merge(held.session) == ()
    assert board_of(held.session).get("1").merge == "rebased"
    await held.session.close()

    assert merge.task_id == "1"
    assert merge.result == "rebased"
    assert_unmade_recheck(merge.detail)
    assert held.tree.commits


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
    assert sole(TurnFinished, events).reason == "error"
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


SPACED_MARKER = '\n# Spec commands.\n[lint]\ncommand = ["ruff", "check"]\n'


class SpacedMarkerTree(BreakingTree):
    """A tree whose every commit tracks the spec marker :data:`SPACED_MARKER`, blank line first."""

    def __init__(self, *merges: Merge) -> None:
        super().__init__(*merges)
        self.tracked[self.base] = [MARKER]

    def _read(self, commit: str, paths: Sequence[str], method: str) -> dict[str, str]:
        self.files[commit, MARKER] = SPACED_MARKER
        return super()._read(commit, paths, method)


async def test_a_runs_copy_and_the_landed_copy_carry_the_same_marker_text() -> None:
    fix = Fix(PlacedSteps())
    fix.tree = SpacedMarkerTree(Merge("rebased"), Merge("merged"))
    proof = replace(PROOF, folder_command=("uv", "run", "pytest"))
    store = store_with(saved(SESSION, TaskState(id="5", task=TaskSpec(prompt="Fix the crash."))))
    await store.save_proof(proof)
    session, _, _ = session_for(
        completes,
        tree=fix.tree,
        habitat_runtime=fix.runtime,
        habitat_checkouts=HabitatCheckouts(fix.checkouts, LOCAL_MIRROR),
        verification=checking((LINT,), UnprovenAtBase(fix.steps)),
        store=store,
    )
    await opened(session, ActivateSession(session=SESSION))
    await send(session, RunTasks())
    await eventually(lambda: board_of(session).get("5").status == "completed")
    copies = fix.copies(session)
    await session.close()

    [(_, run_copy), *_] = copies.written
    [(_, _, landed)] = copies.puts
    marker = landed[MARKER]
    assert marker is not None
    assert marker == run_copy.files[MARKER]
    assert marker.startswith("\n# Spec commands.")


OLD_TEXT = "def test_parse():\n    assert parse_with(OldGate()) == 3\n"
REPAIRED_TEXT = "def test_parse():\n    assert parse_with(MemoryGate()) == 3\n"
AGREED_REPAIR = Appeal(
    "A1",
    "1",
    TEST_FILE,
    "repair",
    "The test uses the old API.",
    state="answered",
    verdict="change",
    answered_by="prover",
    agreed={TEST_FILE: REPAIRED_TEXT},
)


class CommittingTree(LandingTree):
    """A landing tree tracking :attr:`spec`, the spec files its ``HEAD`` holds, from the base's
    marker and test on: each commit holds them, with the files Orbit put for it since in place,
    and the base's other files as they are."""

    def __init__(self) -> None:
        super().__init__()
        self.spec: dict[str, str] = {MARKER: "[bug-regression]\n", TEST_FILE: OLD_TEXT}
        self.staged: dict[str, str | None] = {}
        self.forged: dict[str, str] = {}
        self.tracked[self.base] = sorted(self.spec)
        self.files |= {(self.base, path): text for path, text in self.spec.items()}

    def stage(self, files: Mapping[str, str | None]) -> None:
        self.staged |= files

    async def commit(self, message: str) -> bool:
        committed = await super().commit(message)
        kept = {path: text for path, text in self.spec.items() if path not in self.staged}
        added = {path: text for path, text in self.staged.items() if text is not None}
        self.spec, self.staged = kept | added, {}
        await self._hold(await self.head())
        return committed

    async def commit_as_agent(self, files: Mapping[str, str], subject: str = "") -> None:
        """Commit ``files`` over the spec files ``HEAD`` holds, as an agent would itself, not
        through Orbit, with ``subject`` if given."""
        self.agent_commits += 1
        self.spec |= files
        head = await self.head()
        self.forged |= {head: subject} if subject else {}
        await self._hold(head)

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        listed = await super().list_commits(start, end)
        return [Commit(each.id, self.forged.get(each.id, each.subject)) for each in listed]

    async def _hold(self, commit: str) -> None:
        others = [path for path in self.tracked[self.base] if not path.startswith("spec/")]
        held = {**await self.read_files(self.base, others), **self.spec}
        self.tracked[commit] = sorted(held)
        self.files |= {(commit, path): text for path, text in held.items()}


class StackedOnRepair:
    """A session whose merges are held by a failed ``stress`` set, task 1 pending with ``appeal``
    answered, its repair of :data:`TEST_FILE` agreed unless given, its coder's tasks playing
    ``scripts``, else completing, and committing what Orbit puts in :attr:`tree`; the steps run are
    noted in :attr:`steps`."""

    def __init__(self, *scripts: Script, appeal: Appeal = AGREED_REPAIR) -> None:
        task = TaskState(id="1", task=TaskSpec(prompt="Add A."))
        self.store = store_with(saved(SESSION, task, appeals=(appeal,), last_appeal=1))
        self.store.holds = (HOLD,)
        self.fix, self.tree = Fix(PlacedSteps()), CommittingTree()
        self.steps = SetSteps(stress=[True])
        self.session, _, self.launcher = session_for(
            *(scripts or (claims_done,) * 3),
            tree=self.tree,
            habitat_runtime=self.fix.runtime,
            habitat_checkouts=HabitatCheckouts(self.fix.checkouts, LOCAL_MIRROR),
            verification=checking((LINT,), UnprovenAtBase(self.steps)),
            sets=(STRESS,),
            store=self.store,
            triggers=NO_REVIEW,
        )
        self.fix.copies(self.session).on_put = self.tree.stage

    async def hold_a(self) -> None:
        await opened(self.session, ActivateSession(session=SESSION))
        _, holds = parts_of(self.session)
        await eventually(lambda: holds.held)
        await send(self.session, RunTasks())
        await eventually(lambda: list_waiting_to_merge(self.session) == ("1",))

    async def run_next(self, prompt: str) -> SpecMount:
        """The copy the coder's run of a task added with ``prompt`` mounts, once it completes."""
        written = self.fix.copies(self.session).written
        before = len(written)
        await start(self.session, prompt)
        await eventually(lambda: board_of(self.session).tasks[-1].status == "completed")
        _, mount = written[before]
        return mount


def find_test_text(mount: SpecMount) -> str:
    [held] = [tracked for tracked in mount.base if tracked.path == TEST_FILE]
    return held.data.decode()


async def test_a_task_stacked_on_held_work_mounts_the_repair_that_work_carries() -> None:
    stacked = StackedOnRepair()
    await stacked.hold_a()

    mount = await stacked.run_next("Add B.")
    waiting = list_waiting_to_merge(stacked.session)
    await stacked.session.close()

    assert waiting == ("1", "2")
    assert TEST_FILE not in mount.files
    assert find_test_text(mount) == REPAIRED_TEXT


async def test_a_task_after_the_held_repair_lands_mounts_the_repaired_test() -> None:
    stacked = StackedOnRepair()
    await stacked.hold_a()
    parts_of(stacked.session)[0].run("stress", "nightly")
    await eventually(lambda: board_of(stacked.session).get("1").merge == "merged")

    mount = await stacked.run_next("Add C.")
    await stacked.session.close()

    assert find_test_text(mount) == REPAIRED_TEXT


async def dispute_the_repaired_test(call: Call) -> TurnEndReason:
    await call("get_task")
    await call(APPEAL_SPEC, test=TEST_FILE, kind="behaviour", reason="It still reads oddly.")
    return "completed"


async def test_an_appeal_from_a_task_stacked_on_held_work_shows_the_planner_the_held_test() -> None:
    stacked = StackedOnRepair(claims_done, dispute_the_repaired_test)
    stacked.launcher.planner_turns = [chats]
    await stacked.hold_a()

    await start(stacked.session, "Add B.")
    await eventually(lambda: board_of(stacked.session).get("2").status == "pending")
    await eventually(
        lambda: [each for each in stacked.launcher.launches if each.agent.role == PLANNER]
    )
    [launch] = [each for each in stacked.launcher.launches if each.agent.role == PLANNER]
    await stacked.session.close()

    assert REPAIRED_TEXT.strip() in launch.prompt
    assert OLD_TEXT.strip() not in launch.prompt


SPEC_LINT_COMMAND = ("ruff", "check", "spec/lint")
LINT_MARKER = (
    '[bug-regression]\ncommand = ["pytest", "spec/bug-regression"]\n\n'
    '[lint]\ncommand = ["ruff", "check", "spec/lint"]\n'
)


async def test_a_task_stacked_on_held_work_runs_the_spec_steps_of_the_marker_it_holds() -> None:
    marker_changed = replace(AGREED_REPAIR, agreed={**AGREED_REPAIR.agreed, MARKER: LINT_MARKER})
    stacked = StackedOnRepair(appeal=marker_changed)
    await stacked.hold_a()
    before = stacked.steps.commands.count(SPEC_LINT_COMMAND)

    await stacked.run_next("Add B.")
    await stacked.session.close()

    assert (before, stacked.steps.commands.count(SPEC_LINT_COMMAND)) == (0, 1)


WEAKENED_TEXT = "def test_parse():\n    assert True\n"


async def test_a_task_stacked_on_held_work_starts_on_its_tip_not_on_an_agents_commit_above() -> (
    None
):
    starts: list[str | None] = []

    async def notes_its_start(call: Call) -> TurnEndReason:
        await call("get_task")
        lane = work_lane_of(stacked.session)
        assert lane is not None
        starts.append(lane.find_work_start("2"))
        await call("complete_task", summary="Fixed")
        return "completed"

    stacked = StackedOnRepair(claims_done, notes_its_start)
    await stacked.hold_a()
    await stacked.tree.commit_as_agent({TEST_FILE: WEAKENED_TEXT})

    mount = await stacked.run_next("Add B.")
    await stacked.session.close()

    assert starts == ["c1"]
    assert find_test_text(mount) == REPAIRED_TEXT


async def test_an_agents_commit_reusing_the_held_subject_is_left_out_of_the_start() -> None:
    starts: list[str | None] = []

    async def notes_its_start(call: Call) -> TurnEndReason:
        await call("get_task")
        lane = work_lane_of(stacked.session)
        assert lane is not None
        starts.append(lane.find_work_start("2"))
        await call("complete_task", summary="Fixed")
        return "completed"

    stacked = StackedOnRepair(claims_done, notes_its_start)
    await stacked.hold_a()
    forged = {TEST_FILE: WEAKENED_TEXT, MARKER: LINT_MARKER}
    await stacked.tree.commit_as_agent(forged, subject="Subject of c1")

    mount = await stacked.run_next("Add B.")
    await stacked.session.close()

    assert starts == ["c1"]
    assert find_test_text(mount) == REPAIRED_TEXT
    assert SPEC_LINT_COMMAND not in stacked.steps.commands


async def test_a_marker_an_agent_committed_above_held_work_adds_no_spec_steps() -> None:
    stacked = StackedOnRepair()
    await stacked.hold_a()
    await stacked.tree.commit_as_agent({MARKER: LINT_MARKER})

    await stacked.run_next("Add B.")
    await stacked.session.close()

    assert SPEC_LINT_COMMAND not in stacked.steps.commands
