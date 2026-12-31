import asyncio
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.carried_proofs import SessionCommands
from orbit.agent.application.ports import Merge, ReadFailed, TreeFailed
from orbit.agent.application.spec_steps import SpecSteps
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Claim, Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import PROOFS_FRESH, CheckEntry, CheckRun, CheckWindow, Reuse
from orbit.agent.domain.proofs import (
    OfferedCommand,
    Proof,
    ProofKind,
    StoredProof,
    list_offered_commands,
)
from orbit.agent.domain.spec_folder import SPEC_LINT, SPEC_TESTS, read_marker_commands
from orbit.agent.domain.verification import VerificationStep
from orbit.execution import ignore_awaited
from orbit.protocol import Event, Notice, TaskSpec, ToolCallStarted, TurnEndReason
from tests.agent_fakes import (
    RUN_PLACE,
    Call,
    FakeTree,
    FakeWriteTree,
    Script,
    Steps,
    build_desk,
    checking,
    claims_done,
    find_no_work_start,
    local_step_images,
    read_notices,
    session_for,
    settle,
    start,
)
from tests.gated_tree_helpers import GatedTree
from tests.merge_hold_helpers import LandingTree

LINT = VerificationStep("Lint", ("ruff", "check"))
MARKER = "spec/orbit.toml"
TESTS_ONLY = '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]'
BOTH = f'{TESTS_ONLY}\n\n[lint]\ncommand = ["ruff", "check", "--config", "spec/lint/ruff.toml"]'
RUFF = ("ruff", "check", "--config", "spec/lint/ruff.toml")
ROOT = "/work"


def marked_tree(text: str | None) -> FakeTree:
    tree = FakeTree()
    tree.tracked["base"] = [] if text is None else [MARKER]
    if text is not None:
        tree.files["base", MARKER] = text
    return tree


def carried(
    kind: ProofKind, folder_command: tuple[str, ...] | None, number: int = 1
) -> StoredProof:
    proof = Proof(
        session_id="auth",
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind=kind,
        files={},
        command=("true",),
        place=None,
        note="",
        output="",
        at=datetime(2026, 3, 14, tzinfo=UTC),
        folder_command=folder_command,
    )
    return StoredProof(number, proof)


@dataclass
class Replies:
    texts: list[str] = field(default_factory=list)


def calls(replies: Replies, *made: ToolCall) -> Script:
    async def script(call: Call) -> TurnEndReason:
        for tool, arguments in made:
            replies.texts.append((await call(tool, **arguments)).text)
        return "completed"

    return script


@dataclass
class Ran:
    steps: Steps
    replies: Replies
    published: list[Event]
    window: CheckWindow

    @property
    def notices(self) -> list[str]:
        return read_notices(self.published)


async def run_task(
    tree: FakeTree,
    steps: Steps,
    *made: ToolCall,
    proofs: tuple[StoredProof, ...] = (),
    stream: tuple[Event, ...] = (),
) -> Ran:
    replies = Replies()
    return await run_script(tree, steps, Played(calls(replies, *made), replies), proofs, stream)


@dataclass(frozen=True)
class Played:
    script: Script
    replies: Replies


async def run_script(
    tree: FakeTree,
    steps: Steps,
    played: Played,
    proofs: tuple[StoredProof, ...] = (),
    stream: tuple[Event, ...] = (),
) -> Ran:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    async def carry(task_id: str) -> tuple[StoredProof, ...]:
        return proofs

    tasks = Tasks(TaskBoard(), publish)
    verification = Verification(steps, FakeWriteTree(*["tree"] * 20))
    verifier = Verifier(verification, lambda: (LINT,), tasks, publish)
    verifier.images = local_step_images()
    verifier.spec_steps = SpecSteps(tree, None, publish, find_no_work_start)
    desk, launcher = build_desk(publish, played.script, task_checks=(LINT,))
    launcher.streams = [stream]
    desk.carried_proofs = carry
    task_id = tasks.board.add(TaskSpec(prompt="Do it."))
    agent_run = AgentRun(task_id, tasks, verifier, desk)
    await asyncio.wait_for(agent_run.run("before", ROOT, place=RUN_PLACE), 5)
    return Ran(steps, played.replies, published, agent_run._run_window.window)


type ToolCall = tuple[str, dict[str, str]]

GET_TASK: ToolCall = ("get_task", {})
CLAIM: ToolCall = ("complete_task", {"summary": "done"})
PASS: ToolCall = ("run_check", {})


async def test_a_coders_task_verifies_with_spec_lint_and_spec_tests_before_the_task_checks() -> (
    None
):
    ran = await run_task(marked_tree(BOTH), Steps(True, True, True), GET_TASK, CLAIM)

    assert ran.steps.runs == [SPEC_LINT, SPEC_TESTS, "Lint"]


async def test_get_task_lists_the_spec_steps_first() -> None:
    ran = await run_task(marked_tree(BOTH), Steps(True, True, True), GET_TASK, CLAIM)

    assert "with these checks, in order: `Spec lint`, `Spec tests`, `Lint`." in ran.replies.texts[0]


async def test_run_check_naming_spec_tests_runs_just_it() -> None:
    ran = await run_task(
        marked_tree(BOTH), Steps(*[True] * 9), GET_TASK, ("run_check", {"step": SPEC_TESTS})
    )

    assert ran.steps.runs[0] == SPEC_TESTS
    assert ran.steps.runs[1] == SPEC_LINT
    assert ran.replies.texts[1].startswith("Spec tests: passed")


async def test_run_check_naming_no_step_runs_the_spec_steps_first() -> None:
    ran = await run_task(marked_tree(BOTH), Steps(*[True] * 9), GET_TASK, PASS)

    assert ran.steps.runs[:3] == [SPEC_LINT, SPEC_TESTS, "Lint"]
    assert ran.replies.texts[1].startswith("Spec lint: passed")


async def test_a_failed_spec_step_asks_for_a_fix_the_coder_can_check() -> None:
    ran = await run_task(marked_tree(TESTS_ONLY), Steps(False, True, True), GET_TASK, CLAIM, CLAIM)

    assert ran.steps.runs == [SPEC_TESTS, SPEC_TESTS, "Lint"]
    assert "Fix the failed verification step: Spec tests" in ran.replies.texts[1]
    assert "run_check" in ran.replies.texts[1]


async def test_a_marker_with_only_bug_regression_gives_only_spec_tests() -> None:
    ran = await run_task(marked_tree(TESTS_ONLY), Steps(True, True), GET_TASK, CLAIM)

    assert ran.steps.runs == [SPEC_TESTS, "Lint"]


async def test_a_base_without_a_marker_verifies_with_the_task_checks_alone() -> None:
    ran = await run_task(marked_tree(None), Steps(True), GET_TASK, CLAIM)

    assert ran.steps.runs == ["Lint"]
    assert ran.notices == []


async def test_a_carried_proof_of_a_new_kind_gets_its_folder_commands_step() -> None:
    proof = carried("rule", RUFF)

    ran = await run_task(
        marked_tree(TESTS_ONLY), Steps(*[True] * 4), GET_TASK, CLAIM, proofs=(proof,)
    )

    assert ran.steps.runs == ["Proof F1 of batch-1", SPEC_LINT, SPEC_TESTS, "Lint"]


async def test_run_check_gives_the_spec_steps_the_tasks_carried_proofs() -> None:
    made = (GET_TASK, PASS, ("run_check", {"step": SPEC_LINT}))

    ran = await run_task(
        marked_tree(TESTS_ONLY), Steps(*[True] * 9), *made, proofs=(carried("rule", RUFF),)
    )

    assert "with these checks, in order: `Spec lint`, `Spec tests`, `Lint`." in ran.replies.texts[0]
    assert ran.steps.runs[:3] == [SPEC_LINT, SPEC_TESTS, "Lint"]
    assert ran.replies.texts[2].startswith("Spec lint: passed")


def build_lint_start(call_id: str) -> ToolCallStarted:
    return ToolCallStarted(
        turn_id="agent-1",
        agent_id="agent-1",
        call_id=call_id,
        name="mcp__orbit__run_check",
        arguments={"step": LINT.name},
    )


class MovingTree(FakeTree):
    """A tree carrying the marker whose base moves once the marker is first read, the first read
    at the moved base failing."""

    def __init__(self) -> None:
        super().__init__()
        self.tracked = {"base": [MARKER], "moved": [MARKER]}
        self.files = {("base", MARKER): TESTS_ONLY, ("moved", MARKER): TESTS_ONLY}

    async def read_blobs(self, commit: str, paths: Collection[str]) -> dict[str, str]:
        read = await super().read_blobs(commit, paths)
        if commit == "base":
            self.base = "moved"
            self.failures["read_files"] = TreeFailed("git can't read the marker")
        return read


async def test_a_run_check_whose_steps_cant_be_listed_leaves_no_open_call_for_its_retry() -> None:
    lint = ("run_check", {"step": LINT.name})
    stream = (build_lint_start("check-1"), build_lint_start("check-2"))

    ran = await run_task(MovingTree(), Steps(*[True] * 9), GET_TASK, lint, lint, stream=stream)

    assert ran.replies.texts[1].endswith("git can't read the marker")
    assert ran.replies.texts[2].startswith("Lint: passed")
    [entry] = ran.window.entries
    assert (entry.call_id, entry.number) == ("check-2", 1)
    assert entry.run is not None


def build_gated_marked_tree() -> GatedTree:
    tree = GatedTree()
    tree.tracked = {"base": [MARKER], "moved": [MARKER]}
    tree.files = {("base", MARKER): TESTS_ONLY, ("moved", MARKER): TESTS_ONLY}
    tree.gate.set()
    return tree


def hold_next_marker_read(tree: GatedTree) -> None:
    tree.gate.clear()
    tree.reading.clear()
    tree.base = "moved"


def cancel_listing_then_check(tree: GatedTree) -> Played:
    replies = Replies()

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        hold_next_marker_read(tree)
        listing = asyncio.ensure_future(call("run_check", step=LINT.name))
        await asyncio.wait_for(tree.reading.wait(), 5)
        listing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await listing
        tree.gate.set()
        replies.texts.append((await call("run_check", step=LINT.name)).text)
        return "completed"

    return Played(script, replies)


async def test_a_run_check_cancelled_while_listing_steps_leaves_no_open_call_for_its_retry() -> (
    None
):
    tree = build_gated_marked_tree()
    stream = (build_lint_start("check-1"), build_lint_start("check-2"))

    ran = await run_script(tree, Steps(*[True] * 9), cancel_listing_then_check(tree), stream=stream)

    assert ran.replies.texts[0].startswith("Lint: passed")
    [entry] = ran.window.entries
    assert (entry.call_id, entry.number) == ("check-2", 1)
    assert entry.run is not None


LOCAL_ENVIRONMENT = "digest:local"
PYTEST = ("uv", "run", "pytest", "spec/bug-regression")


def passed_at(tree: str, *steps: VerificationStep) -> CheckWindow:
    entries = tuple(
        CheckEntry(
            f"call-{number}",
            step.name,
            number,
            number,
            "clear",
            CheckRun(step.name, step.command, "passed", tree, tree, LOCAL_ENVIRONMENT),
        )
        for number, step in enumerate(steps)
    )
    return CheckWindow(position=len(steps), in_flight=frozenset(), entries=entries)


async def check_reusing(steps: Steps, proofs: tuple[StoredProof, ...]) -> list[Event]:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    tasks = Tasks(TaskBoard(), publish)
    verifier = Verifier(Verification(steps, FakeWriteTree("tree")), lambda: (LINT,), tasks, publish)
    verifier.images = local_step_images()
    verifier.spec_steps = SpecSteps(marked_tree(TESTS_ONLY), None, publish, find_no_work_start)
    task_id = tasks.board.add(TaskSpec(prompt="Do it."))
    window = passed_at("tree", VerificationStep(SPEC_TESTS, PYTEST), LINT)
    claim = Claim(reuse=Reuse(window, LOCAL_ENVIRONMENT), proofs=proofs)
    assert await verifier.check(task_id, "before", ROOT, claim) is None
    return published


async def test_a_task_without_proofs_reuses_its_spec_steps_passes() -> None:
    steps = Steps()

    published = await check_reusing(steps, ())

    assert steps.runs == []
    assert Notice(message="Reused 2 of 2 checks.") in published


async def test_a_task_carrying_proofs_runs_its_spec_steps_fresh() -> None:
    steps = Steps(True, True, True)

    published = await check_reusing(steps, (carried("test", ("pytest",)),))

    assert steps.runs == ["Proof F1 of batch-1", SPEC_TESTS, "Lint"]
    assert Notice(message=PROOFS_FRESH) in published


async def test_a_malformed_marker_gives_one_notice_and_no_spec_steps() -> None:
    made = (GET_TASK, PASS, CLAIM)

    ran = await run_task(marked_tree("[lint"), Steps(*[True] * 9), *made)

    assert ran.steps.runs == ["Lint", "Lint"]
    error = read_marker_commands("[lint")
    assert isinstance(error, str)
    assert [notice for notice in ran.notices if MARKER in notice] == [
        f"{MARKER} can't be read, so tasks run neither Spec lint nor Spec tests until it"
        f" changes: {error}"
    ]


async def test_a_workspaces_coders_verify_with_the_configured_spec_folders_steps() -> None:
    steps = Steps(True, True)
    tree = LandingTree()
    tree.tracked["base"] = ["checks/orbit.toml"]
    tree.files["base", "checks/orbit.toml"] = TESTS_ONLY
    session, _, _ = session_for(
        claims_done, tree=tree, verification=checking((LINT,), steps), spec_folder="checks"
    )

    await start(session)
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert steps.runs == [SPEC_TESTS, "Lint"]


@pytest.mark.parametrize(
    ("marker", "spec_steps"), [(TESTS_ONLY, [SPEC_TESTS]), (BOTH, [SPEC_LINT, SPEC_TESTS])]
)
async def test_a_rebase_recheck_runs_the_spec_steps_before_the_task_checks(
    marker: str, spec_steps: list[str]
) -> None:
    steps = Steps(*[True] * 6)
    tree = LandingTree(Merge("rebased"))
    tree.tracked["base"] = [MARKER]
    tree.files["base", MARKER] = marker
    written = FakeWriteTree(*[f"tree-{number}" for number in range(9)])
    verification = checking((LINT,), steps, written)
    session, _, _ = session_for(claims_done, tree=tree, verification=verification)

    await start(session)
    await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert steps.runs == [*spec_steps, "Lint"] * 2


COMMANDLESS_RULE = carried("rule", None, number=2)
RUFF_GIVER = carried("rule", RUFF)


def verifier_reading(read: SessionCommands) -> Verifier:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    verifier = Verifier(Verification(Steps()), lambda: (LINT,), tasks, ignore_awaited)
    verifier.spec_steps = SpecSteps(
        marked_tree(TESTS_ONLY), None, ignore_awaited, find_no_work_start
    )
    verifier.session_commands = read
    return verifier


async def list_ruff_giver() -> tuple[OfferedCommand, ...]:
    return list_offered_commands((RUFF_GIVER, COMMANDLESS_RULE))


async def fail_session_read() -> tuple[OfferedCommand, ...]:
    raise ReadFailed("database is locked")


async def test_a_carried_subfolder_gets_its_spec_step_from_a_session_proofs_command() -> None:
    verifier = verifier_reading(list_ruff_giver)

    steps = await verifier.list_steps("1", (COMMANDLESS_RULE,))

    assert steps == (VerificationStep(SPEC_LINT, RUFF), VerificationStep(SPEC_TESTS, PYTEST), LINT)


async def test_unreadable_session_proofs_leave_the_steps_of_the_carried_proofs_alone() -> None:
    verifier = verifier_reading(fail_session_read)

    steps = await verifier.list_steps("1", (COMMANDLESS_RULE,))

    assert steps == (VerificationStep(SPEC_TESTS, PYTEST), LINT)


async def test_a_task_carrying_no_proofs_reads_no_session_proofs() -> None:
    reads: list[None] = []

    async def read() -> tuple[OfferedCommand, ...]:
        reads.append(None)
        return list_offered_commands((RUFF_GIVER,))

    steps = await verifier_reading(read).list_steps("1", ())

    assert steps == (VerificationStep(SPEC_TESTS, PYTEST), LINT)
    assert reads == []
