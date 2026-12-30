import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pytest

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.fails_before import FailsBefore, FailsBeforeSite
from orbit.agent.application.ports import ContainerPlace, TreeFailed
from orbit.agent.application.proof_runs import ProofRuns, ProofSite
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import (
    NO_CONTEXT,
    Claim,
    StepContext,
    Verification,
    Verifier,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import ConfiguredChecks, Setup, TestPathEntry
from orbit.agent.domain.fails_before import FAILS_BEFORE_STEP, NO_NEW_TEST, NO_TEST_PATHS
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.step_images import DigestSteps, StepImage, StepsRefused
from orbit.agent.domain.trees import GitFailed, ListedPaths, NotTaken
from orbit.agent.domain.verification import (
    Killed,
    StepFailed,
    StepFailure,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.agent.external.workspace import (
    list_changed_paths,
    open_workspace_files,
    write_workspace_tree,
)
from orbit.protocol import Event, Notice, TaskSpec, TurnEndReason
from orbit.tracing import SpanEventName, use_span
from tests.agent_fakes import (
    Call,
    FakeStore,
    FakeTree,
    board_of,
    claims_done,
    host_verifier_of,
    local_step_images,
    session_for,
    start,
    work_lane_of,
)
from tests.git_repo import commit_file, git, repo
from tests.habitat_fakes import CHECKOUTS, EventSpan, FakeCheckouts
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.waiting import eventually

__all__ = ["repo"]

LINT = VerificationStep("Lint", ("lint",))
PYTEST = ("uv", "run", "pytest", "-q")
ENTRY = TestPathEntry(paths=("tests/**/test_*.py",), command=PYTEST)
NEW_TEST = "tests/test_bug.py"
NEW_TEXT = "def test_bug():\n    assert parse('') == 3"
ASSERTED = StepFailed("E   assert 2 == 3\n1 failed", 1)
PROOF = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={"spec/bug-regression/test_parse.py": "def test_parse():\n    assert parse('') == 3\n"},
    command=("uv", "run", "pytest", "spec/bug-regression/test_parse.py"),
    place=None,
    note="",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
)
TEST_PROOF = StoredProof(1, PROOF)
RULE_PROOF = StoredProof(2, replace(PROOF, finding="F2", kind="rule", place="src.py"))
PROOF_STEP = "Proof F1 of batch-1"
RAN_BEFORE = "New tests before the fix: uv run pytest -q"


def images_making(checkouts: FakeCheckouts, runtime: LocalRuntime) -> StepImages:
    record = prove_habitat("ws", None, ("Dockerfile",))
    run = RunSite(runtime, addresses=RunAddresses())
    return StepImages(ContainerSite(run, "ws", LOCAL_MIRROR, lambda: record, checkouts))


class Log:
    """Step runners noting each run's name in one shared :attr:`names`; :attr:`outcomes` gives a
    run's outcome by name, else it passes; while :attr:`gate` is set, the runs before the fix wait
    for it first."""

    def __init__(self) -> None:
        self.names: list[str] = []
        self.commands: list[tuple[str, ...]] = []
        self.places: list[tuple[str, ContainerPlace]] = []
        self.outcomes: dict[str, StepOutcome] = {}
        self.gate: asyncio.Event | None = None

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.names.append(step.name)
        self.commands.append(step.command)
        self.places.append((step.name, place))
        if self.gate is not None and step.name == RAN_BEFORE:
            await self.gate.wait()
        return self.outcomes.get(step.name, StepPassed("ok"))


class Fixing:
    """A fix of task ``1`` in the git repository at ``root``, its work sitting on the repository's
    ``HEAD``, or starting on the commit :attr:`starts` records for its task; the verifier and the
    runs before the fix share one check slot."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.log = Log()
        self.log.outcomes[RAN_BEFORE] = ASSERTED
        self.events: list[Event] = []
        self.entries: tuple[TestPathEntry, ...] = (ENTRY,)
        self.tree = FakeTree()
        self.tree.caught_up = git(root, "rev-parse", "HEAD")
        self.starts: dict[str, str] = {}
        self.checkouts = FakeCheckouts()
        self.slots = CheckSlots(1)
        self.runtime = LocalRuntime()
        self.images = images_making(self.checkouts, self.runtime)
        self.tasks = Tasks(TaskBoard(), self.publish)
        self.task_id = self.tasks.board.add(TaskSpec(prompt="Fix parsing.", role="coder"))
        verification = Verification(
            self.log,
            write_workspace_tree,
            changed_paths=list_changed_paths,
            open_tree_files=open_workspace_files,
        )
        self.verifier = Verifier(verification, lambda: (LINT,), self.tasks, self.publish)
        self.verifier.images = local_step_images()
        self.verifier.seat = self.seat()
        self.fails_before = FailsBefore(self.site(verification))
        self.verifier.fails_before = self.fails_before.check

    def seat(self) -> CheckSeat:
        return CheckSeat(lambda: self.slots, "ws", lambda: BACKGROUND)

    def site(self, verification: Verification) -> FailsBeforeSite:
        proofs = ProofSite(
            self.tree,
            self.checkouts,
            self.log,
            self.publish,
            self.seat(),
            self.images,
            partial(FakeStore(workspace_id="ws").list_kept_proof_paths, "s1"),
            partial(FakeStore(workspace_id="ws").list_offered_commands, "s1"),
            None,
        )
        assert verification.changed_paths is not None
        return FailsBeforeSite(
            self.tree,
            self.starts.get,
            ProofRuns(proofs),
            verification.changed_paths,
            open_workspace_files,
            lambda: self.entries,
            None,
            self.publish,
        )

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    @property
    def notices(self) -> list[str]:
        return [event.message for event in self.events if isinstance(event, Notice)]

    @property
    def image(self) -> StepImage:
        return self.images.choose_image()

    @property
    def fresh(self) -> str:
        return f"{CHECKOUTS}/ws/fails-before-{self.task_id}"

    async def claim(
        self, *proofs: StoredProof, context: StepContext = NO_CONTEXT
    ) -> StepFailure | Killed | MissingTool | None:
        before = await write_workspace_tree(self.root)
        self.work()
        claim = Claim(context, proofs=proofs)
        return await self.verifier.check(self.task_id, before, str(self.root), claim)

    def list_images_run(self, name: str) -> list[str]:
        started = dict(self.runtime.started)
        return [started[place.container_id].image for ran, place in self.log.places if ran == name]

    def work(self) -> None:
        (self.root / "src.py").write_text("x = 2\n")

    def add(self, path: str, text: str = NEW_TEXT) -> None:
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)


@pytest.fixture
def fixing(repo: Path) -> Fixing:
    (repo / "tests").mkdir()
    commit_file(repo, "tests/test_old.py", "def test_old():\n    assert True\n", "old test")
    commit_file(repo, "src.py", "x = 1\n", "source")
    return Fixing(repo)


async def test_a_new_test_failing_before_the_fix_verifies_on(fixing: Fixing) -> None:
    fixing.add(NEW_TEST)

    assert await fixing.claim(TEST_PROOF) is None
    assert fixing.log.names == [PROOF_STEP, RAN_BEFORE, LINT.name]
    assert fixing.checkouts.made == [(fixing.fresh, fixing.tree.caught_up)]
    assert fixing.checkouts.written == [(fixing.fresh, {NEW_TEST: NEW_TEXT})]
    assert fixing.log.commands[1] == (*PYTEST, NEW_TEST)
    assert fixing.checkouts.dropped == [fixing.fresh]


WAITING_TEST = "tests/test_fuzz_round.py"


def stack_on_waiting_work(fixing: Fixing) -> str:
    """Commit work waiting to merge, a tool and its test, on top of the base the fix's tree
    sits on, and record its tip as the commit the fix's own work starts on."""
    (fixing.root / "tools").mkdir()
    commit_file(fixing.root, "tools/fuzz_round.py", "ROUNDS = 3\n", "fuzz round tool")
    commit_file(fixing.root, WAITING_TEST, "from tools.fuzz_round import ROUNDS\n", "fuzz test")
    waiting = git(fixing.root, "rev-parse", "HEAD")
    fixing.starts[fixing.task_id] = waiting
    return waiting


async def test_a_fix_stacked_on_waiting_work_runs_only_its_own_new_tests_at_the_works_tip(
    fixing: Fixing,
) -> None:
    waiting = stack_on_waiting_work(fixing)
    fixing.add(NEW_TEST)

    assert await fixing.claim(TEST_PROOF) is None
    assert fixing.log.commands[1] == (*PYTEST, NEW_TEST)
    assert fixing.checkouts.made == [(fixing.fresh, waiting)]
    assert fixing.checkouts.written == [(fixing.fresh, {NEW_TEST: NEW_TEXT})]


async def test_a_fix_stacked_on_waiting_work_without_a_test_of_its_own_asks_for_one(
    fixing: Fixing,
) -> None:
    stack_on_waiting_work(fixing)
    fixing.work()

    assert await fixing.claim(TEST_PROOF) == StepFailure(FAILS_BEFORE_STEP, NO_NEW_TEST)
    assert fixing.checkouts.made == []


async def test_a_stacked_fixs_own_new_test_passing_before_it_goes_back(fixing: Fixing) -> None:
    stack_on_waiting_work(fixing)
    fixing.log.outcomes[RAN_BEFORE] = StepPassed("1 passed")
    fixing.add(NEW_TEST)

    found = await fixing.claim(TEST_PROOF)

    assert found is not None and not isinstance(found, Killed | MissingTool)
    assert found.step == FAILS_BEFORE_STEP
    assert fixing.log.commands[1] == (*PYTEST, NEW_TEST)


async def test_the_recorded_start_is_used_when_the_base_moves_after_it_was_recorded(
    fixing: Fixing,
) -> None:
    waiting = stack_on_waiting_work(fixing)
    moved = git(fixing.root, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "landed")
    fixing.tree.caught_up = moved
    fixing.add(NEW_TEST)

    assert await fixing.claim(TEST_PROOF) is None
    assert fixing.checkouts.made == [(fixing.fresh, waiting)]


async def test_a_new_test_passing_before_the_fix_goes_back_naming_it(fixing: Fixing) -> None:
    fixing.log.outcomes[RAN_BEFORE] = StepPassed("1 passed")
    fixing.add(NEW_TEST)

    found = await fixing.claim(TEST_PROOF)

    assert found == StepFailure(
        FAILS_BEFORE_STEP,
        "Your new tests pass on the code before your change, so they don't show the bug:"
        f" {NEW_TEST}. Make them fail there.\n\nThey passed:\n\n1 passed",
    )
    assert fixing.log.names == [PROOF_STEP, RAN_BEFORE]


async def test_a_new_test_that_cant_import_before_the_fix_goes_back_without_saying_it_passes(
    fixing: Fixing,
) -> None:
    fixing.log.outcomes[RAN_BEFORE] = StepFailed("E   ModuleNotFoundError: No module named 'x'", 2)
    fixing.add(NEW_TEST)

    found = await fixing.claim(TEST_PROOF)

    assert found == StepFailure(
        FAILS_BEFORE_STEP,
        "Your new tests don't fail on an assertion on the code before your change, so they"
        f" don't show the bug: {NEW_TEST}. Make them fail there on an assertion.\n\n"
        "The test failed before any test body ran: ModuleNotFoundError.",
    )


async def test_each_entrys_files_run_once_with_its_command(fixing: Fixing) -> None:
    web = TestPathEntry(paths=("web/**/*.test.ts",), command=("npx", "vitest", "run"))
    fixing.entries = (ENTRY, web)
    fixing.log.outcomes["New tests before the fix: npx vitest run"] = ASSERTED
    fixing.add(NEW_TEST)
    fixing.add("tests/unit/test_more.py")
    fixing.add("web/a.test.ts", "it('fails', () => expect(1).toBe(2))")

    assert await fixing.claim(TEST_PROOF) is None
    assert fixing.log.commands[1:3] == [
        (*PYTEST, NEW_TEST, "tests/unit/test_more.py"),
        ("npx", "vitest", "run", "web/a.test.ts"),
    ]


async def test_a_test_proof_with_no_new_matching_test_asks_for_one(fixing: Fixing) -> None:
    fixing.add("tests/helpers.py")

    assert await fixing.claim(TEST_PROOF) == StepFailure(FAILS_BEFORE_STEP, NO_NEW_TEST)
    assert fixing.checkouts.made == []
    assert fixing.log.names == [PROOF_STEP]


async def test_a_rule_proof_with_no_new_test_skips_the_check(fixing: Fixing) -> None:
    assert await fixing.claim(RULE_PROOF) is None
    assert fixing.checkouts.made == []
    assert fixing.log.names == ["Proof F2 of batch-1", LINT.name]


async def test_a_rule_proof_with_a_new_test_runs_it(fixing: Fixing) -> None:
    fixing.log.outcomes[RAN_BEFORE] = StepPassed("1 passed")
    fixing.add(NEW_TEST)

    found = await fixing.claim(RULE_PROOF)

    assert found is not None and not isinstance(found, Killed | MissingTool)
    assert found.step == FAILS_BEFORE_STEP


async def test_changed_test_files_arent_run(fixing: Fixing) -> None:
    (fixing.root / "tests/test_old.py").write_text("def test_old():\n    assert False\n")

    assert await fixing.claim(TEST_PROOF) == StepFailure(FAILS_BEFORE_STEP, NO_NEW_TEST)
    assert fixing.checkouts.made == []


async def test_a_deleted_test_file_isnt_run_beside_the_new_test(fixing: Fixing) -> None:
    (fixing.root / "tests/test_old.py").unlink()
    fixing.add(NEW_TEST)

    assert await fixing.claim(TEST_PROOF) is None
    assert fixing.log.commands[1] == (*PYTEST, NEW_TEST)
    assert fixing.checkouts.written == [(fixing.fresh, {NEW_TEST: NEW_TEXT})]


async def test_a_deleted_test_file_alone_asks_for_a_new_test(fixing: Fixing) -> None:
    (fixing.root / "tests/test_old.py").unlink()

    assert await fixing.claim(TEST_PROOF) == StepFailure(FAILS_BEFORE_STEP, NO_NEW_TEST)
    assert fixing.checkouts.made == []


async def test_new_files_under_the_spec_folder_arent_run(fixing: Fixing) -> None:
    fixing.entries = (TestPathEntry(paths=("**/test_*.py",), command=PYTEST),)
    (fixing.root / "spec").mkdir()
    commit_file(fixing.root, "spec/orbit.toml", "[bug-regression]\n", "spec")
    fixing.tree.caught_up = git(fixing.root, "rev-parse", "HEAD")
    before = await write_workspace_tree(fixing.root)
    fixing.add("spec/bug-regression/test_mine.py")
    after = await write_workspace_tree(fixing.root)
    assert isinstance(after, str) and isinstance(before, str)

    found = await fixing.fails_before.check(
        fixing.task_id, str(fixing.root), after, (TEST_PROOF,), fixing.image
    )

    assert found == StepFailure(FAILS_BEFORE_STEP, NO_NEW_TEST)


async def test_without_test_paths_the_check_is_skipped_with_one_notice_per_task(
    fixing: Fixing,
) -> None:
    fixing.entries = ()
    fixing.add(NEW_TEST)

    assert await fixing.claim(TEST_PROOF) is None
    assert await fixing.claim(TEST_PROOF) is None

    assert fixing.notices.count(NO_TEST_PATHS) == 1
    assert fixing.checkouts.made == []
    assert fixing.log.names == [PROOF_STEP, LINT.name] * 2


async def test_without_test_paths_each_task_is_noted_once_of_its_own(fixing: Fixing) -> None:
    fixing.entries = ()
    other = fixing.tasks.board.add(TaskSpec(prompt="Fix printing.", role="coder"))
    after = await write_workspace_tree(fixing.root)
    assert isinstance(after, str)

    for task_id in (fixing.task_id, other, fixing.task_id, other):
        assert (
            await fixing.fails_before.check(
                task_id, str(fixing.root), after, (TEST_PROOF,), fixing.image
            )
            is None
        )

    assert fixing.notices.count(NO_TEST_PATHS) == 2


async def test_a_task_with_no_proofs_never_runs_the_check(fixing: Fixing) -> None:
    fixing.add(NEW_TEST)

    assert await fixing.claim() is None
    assert fixing.checkouts.made == []
    assert NO_TEST_PATHS not in fixing.notices
    assert fixing.log.names == [LINT.name]


async def test_checking_a_task_without_proofs_runs_and_notes_nothing(fixing: Fixing) -> None:
    fixing.entries = ()
    after = await write_workspace_tree(fixing.root)
    assert isinstance(after, str)

    assert (
        await fixing.fails_before.check(fixing.task_id, str(fixing.root), after, (), fixing.image)
        is None
    )
    assert fixing.notices == []


async def test_a_failing_proof_goes_back_before_the_check(fixing: Fixing) -> None:
    fixing.log.outcomes[PROOF_STEP] = StepFailed("1 passed", 1)
    fixing.add(NEW_TEST)

    found = await fixing.claim(TEST_PROOF)

    assert found == StepFailure(VerificationStep(PROOF_STEP, PROOF.command), "1 passed")
    assert fixing.checkouts.made == []


async def test_the_runs_hold_the_verifications_check_slot(fixing: Fixing) -> None:
    fixing.log.gate = asyncio.Event()
    fixing.add(NEW_TEST)
    claiming = asyncio.create_task(fixing.claim(TEST_PROOF))
    await eventually(lambda: RAN_BEFORE in fixing.log.names)
    assert fixing.slots.taken == 1
    fixing.log.gate.set()
    assert await asyncio.wait_for(claiming, 5) is None
    assert fixing.slots.taken == 0


async def test_images_that_refuse_skip_the_check_with_a_notice_not_a_failure(
    fixing: Fixing,
) -> None:
    fixing.add(NEW_TEST)
    after = await write_workspace_tree(fixing.root)
    assert isinstance(after, str)
    refused = StepsRefused("This repository has no proven habitat yet; build one first.")

    with use_span(EventSpan("verify")) as span:
        found = await fixing.fails_before.check(
            fixing.task_id, str(fixing.root), after, (TEST_PROOF,), refused
        )

    notice = (
        "Couldn't check that the fix's new tests fail before it, as they couldn't run:"
        " This repository has no proven habitat yet; build one first."
    )
    assert found is None
    assert fixing.notices == [notice]
    assert span.events == [(SpanEventName.FAILS_BEFORE_UNRUN, {"error": notice})]
    assert fixing.checkouts.made == []


async def test_a_setup_failing_before_the_fix_skips_the_check_and_verification_goes_on(
    fixing: Fixing,
) -> None:
    fixing.tree.setup = Setup(command=("uv", "sync"))
    fixing.log.outcomes["setup"] = StepFailed("error: the lock file is broken", 1)
    fixing.add(NEW_TEST)

    assert await fixing.claim(TEST_PROOF) is None
    assert fixing.log.names == [PROOF_STEP, "setup", LINT.name]
    assert fixing.notices == [
        "Couldn't check that the fix's new tests fail before it, as they couldn't run:"
        " The project's setup failed:\n\nerror: the lock file is broken"
    ]
    assert fixing.checkouts.dropped == [fixing.fresh]


async def test_the_new_tests_run_in_the_image_the_verifier_holds_for_the_claim(
    fixing: Fixing,
) -> None:
    held = DigestSteps("sha256:held")
    fixing.add(NEW_TEST)

    assert await fixing.claim(TEST_PROOF, context=StepContext(image=held)) is None
    assert fixing.list_images_run(RAN_BEFORE) == [held.digest]


async def test_the_recheck_before_landing_doesnt_run_the_check(fixing: Fixing) -> None:
    fixing.add(NEW_TEST)
    root = str(fixing.root)

    assert (
        await fixing.verifier.check(fixing.task_id, NotTaken(), root, Claim(proofs=(TEST_PROOF,)))
        is None
    )
    assert fixing.checkouts.made == []


async def fail_listing(root: str, before: str, after: str) -> ListedPaths:
    return GitFailed()


async def test_git_failing_to_list_the_added_files_raises(fixing: Fixing) -> None:
    site = replace(fixing.site(fixing.verifier.verification), changed_paths=fail_listing)
    after = await write_workspace_tree(fixing.root)
    assert isinstance(after, str)

    with pytest.raises(TreeFailed):
        await FailsBefore(site).check(
            fixing.task_id, str(fixing.root), after, (TEST_PROOF,), fixing.image
        )


async def test_the_host_runs_the_check_with_the_test_paths_in_use(repo: Path) -> None:
    (repo / "tests").mkdir()
    commit_file(repo, "src.py", "x = 1\n", "source")
    tree = FakeTree()
    tree.caught_up = git(repo, "rev-parse", "HEAD")
    verification = Verification(
        Log(),
        write_workspace_tree,
        changed_paths=list_changed_paths,
        open_tree_files=open_workspace_files,
    )
    session, _, _ = session_for(claims_done, tree=tree, verification=verification)
    verifier = host_verifier_of(session)
    check = verifier.fails_before
    image = verifier.images.choose_image()
    (repo / "tests/test_bug.ts").write_text(NEW_TEXT)
    after = await write_workspace_tree(repo)
    assert isinstance(after, str)
    entry = TestPathEntry(paths=("tests/*.ts",), command=("npx", "vitest", "run"))

    unset = await check("1", str(repo), after, (TEST_PROOF,), image)
    session._desk.use_checks(ConfiguredChecks(test_paths=(ENTRY,)))
    unmatched = await check("1", str(repo), after, (TEST_PROOF,), image)
    session._desk.use_checks(ConfiguredChecks(test_paths=(entry,)))
    matched = await check("1", str(repo), after, (TEST_PROOF,), image)

    assert unset is None
    assert unmatched == StepFailure(FAILS_BEFORE_STEP, NO_NEW_TEST)
    assert matched is None
    await session.close()


class RepoTree(FakeTree):
    """A coder tree whose ``HEAD`` is the git repository at ``root``'s."""

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root

    async def head(self) -> str:
        await super().head()
        return git(self.root, "rev-parse", "HEAD")


async def test_the_host_checks_a_running_tasks_new_tests_from_where_its_run_started(
    repo: Path,
) -> None:
    (repo / "tests").mkdir()
    commit_file(repo, "src.py", "x = 1\n", "source")
    started = git(repo, "rev-parse", "HEAD")
    tree = RepoTree(repo)
    tree.failures["find_work_base"] = TreeFailed("the base moved")
    found: list[StepFailure | None] = []
    starts: list[str | None] = []

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        lane = work_lane_of(session)
        assert lane is not None
        starts.append(lane.find_work_start("1"))
        (repo / NEW_TEST).write_text(NEW_TEXT)
        after = await write_workspace_tree(repo)
        assert isinstance(after, str)
        image = verifier.images.choose_image()
        found.append(await verifier.fails_before("1", str(repo), after, (TEST_PROOF,), image))
        await call("complete_task", summary="done")
        return "completed"

    log = Log()
    log.outcomes[RAN_BEFORE] = ASSERTED
    verification = Verification(
        log,
        write_workspace_tree,
        changed_paths=list_changed_paths,
        open_tree_files=open_workspace_files,
    )
    session, _, _ = session_for(script, tree=tree, verification=verification)
    verifier = host_verifier_of(session)
    session._desk.use_checks(ConfiguredChecks(test_paths=(ENTRY,)))
    await start(session, "Fix parsing.")
    await eventually(lambda: board_of(session).get("1").status == "completed")
    lane = work_lane_of(session)
    await session.close()

    assert starts == [started]
    assert found == [None]
    assert "find_work_base" in tree.failures
    assert lane is not None and lane.find_work_start("1") is None
