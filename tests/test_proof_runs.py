import asyncio
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import ContainerPlace, TreeFailed
from orbit.agent.application.proof_runs import ConfirmedProof, ProofRuns, ProofSite
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import ContainerSpec, RunNetwork
from orbit.agent.domain.proofs import HiddenVariant, Proof
from orbit.agent.domain.proving import (
    MAX_PROOF_BYTES,
    ProofAttachment,
    ProofByRule,
    ProofByTest,
    ProofRefused,
    word_proof_size,
)
from orbit.agent.domain.reviews import CommitReview, Finding, ReviewGroup, ReviewJob
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.execution.pending import PendingWrites
from orbit.protocol import OTHER_KIND, Event, Notice
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from tests.agent_fakes import FakeHalt, FakeStore, FakeTree
from tests.habitat_fakes import CHECKOUTS, FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.waiting import eventually

COMMIT = "c0ffee1234567890"
COPY = f"{CHECKOUTS}/ws/review-copy-1"
FRESH = f"{CHECKOUTS}/ws/proof-7"
TEST_FILE = "spec/bug-regression/test_parse.py"
PYTEST = ("uv", "run", "pytest", TEST_FILE)
ASSERTED = StepFailed("E   assert 2 == 3\n1 failed", 1)
AT = datetime(2026, 12, 26, 9, tzinfo=UTC)

MARKER = "spec/orbit.toml"
FOLDER_PYTEST = ("uv", "run", "pytest", "spec/bug-regression")
FOLDER_RUFF = ("ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml")
MARKED = (
    '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]\n\n'
    '[lint]\ncommand = ["ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml"]\n'
)

TEST = ProofByTest("F2", (TEST_FILE,), PYTEST, "The empty line.")
RULE_FILES = ("spec/lint/ruff.toml", "spec/lint/flag.py", "spec/lint/accept.py")
RULE_COMMAND = ("ruff", "check", "--ignore-noqa")
RULE = ProofByRule("F3", RULE_FILES, RULE_COMMAND, "src/app.py")


class ScriptedSteps:
    """A step runner coming out as :attr:`outcomes` says, in turn, failing on an assertion once
    they run out, noting each run; while :attr:`gate` is set, each run waits for it first."""

    def __init__(self, *outcomes: StepOutcome) -> None:
        self.outcomes = list(outcomes)
        self.runs: list[tuple[VerificationStep, str]] = []
        self.gate: asyncio.Event | None = None

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append((step, root))
        if self.gate is not None:
            await self.gate.wait()
        return self.outcomes.pop(0) if self.outcomes else ASSERTED

    @property
    def commands(self) -> list[tuple[str, ...]]:
        return [step.command for step, _ in self.runs]


def images_making(checkouts: FakeCheckouts, runtime: LocalRuntime | None = None) -> StepImages:
    record = prove_habitat("ws", None, ("Dockerfile",))
    run = RunSite(runtime or LocalRuntime(), addresses=RunAddresses())
    return StepImages(ContainerSite(run, "ws", LOCAL_MIRROR, lambda: record, checkouts))


class Proving:
    """Proof runs of a workspace ``ws`` whose prover's copy at :data:`COPY` changed the files
    :attr:`copy` holds, at a reviewed commit tracking :data:`COMMIT`'s ``src/app.py``."""

    def __init__(
        self, steps: ScriptedSteps, images: StepImages | None = None, spec_folder: str | None = None
    ) -> None:
        self.steps = steps
        self.checkouts = FakeCheckouts()
        self.tree = FakeTree()
        self.tree.tracked[COMMIT] = ["src/app.py"]
        self.tree.tracked[FakeTree.base] = [MARKER]
        self.tree.files[(FakeTree.base, MARKER)] = MARKED
        self.store = FakeStore(workspace_id="ws")
        self.halt = FakeHalt()
        self.slots = CheckSlots(1)
        self.events: list[Event] = []
        self.carries = PendingWrites[str]()
        self.checkouts.copy_changes[COPY] = {
            TEST_FILE: "def test_parse():\n    assert parse('') == 3\n",
            "src/app.py": "def parse(text): return 3\n",
            **dict.fromkeys(RULE_FILES, "x = []\n"),
        }
        site = ProofSite(
            self.tree,
            self.checkouts,
            steps,
            self.publish,
            CheckSeat(lambda: self.slots, "ws", lambda: BACKGROUND),
            images or images_making(self.checkouts),
            self.store,
            self.halt,
            lambda: AT,
            lambda: "session-1",
            spec_folder,
            self.carries,
        )
        self.runs = ProofRuns(site)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def confirm(self, attachment: ProofAttachment = TEST) -> ConfirmedProof | ProofRefused:
        return await self.runs.confirm("7", COMMIT, attachment, COPY)


async def test_a_confirmed_test_runs_three_times_in_a_fresh_checkout_holding_only_its_files() -> (
    None
):
    proving = Proving(ScriptedSteps())
    confirmed = await proving.confirm()
    assert confirmed == ConfirmedProof(
        TEST,
        COMMIT,
        {TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"},
        ASSERTED.output,
    )
    assert proving.checkouts.made == [(FRESH, COMMIT)]
    assert proving.checkouts.written == [
        (FRESH, {TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"})
    ]
    assert proving.steps.commands == [PYTEST] * 3
    assert {root for _, root in proving.steps.runs} == {FRESH}
    assert proving.checkouts.dropped == [FRESH]


async def test_a_test_that_passes_is_refused_and_its_checkout_dropped() -> None:
    proving = Proving(ScriptedSteps(StepPassed("1 passed"), StepPassed("1 passed")))
    assert await proving.confirm() == ProofRefused("The test passed on run 1 of 3: it's flaky.")
    assert proving.checkouts.dropped == [FRESH]


async def test_the_projects_setup_runs_before_the_test_in_the_checkout() -> None:
    proving = Proving(ScriptedSteps(StepPassed("installed")))
    proving.tree.setup = Setup(command=("npm", "ci"))
    assert isinstance(await proving.confirm(), ConfirmedProof)
    assert proving.steps.commands == [("npm", "ci"), *[PYTEST] * 3]


async def test_setup_writes_to_the_checkout_and_each_proof_run_sees_it_through_an_overlay() -> None:
    runtime = LocalRuntime()
    checkouts = FakeCheckouts()
    proving = Proving(ScriptedSteps(StepPassed("installed")), images_making(checkouts, runtime))
    proving.tree.setup = Setup(command=("npm", "ci"))
    assert isinstance(await proving.confirm(), ConfirmedProof)
    modes = [
        [bind.mode for bind in spec.binds if bind.source == FRESH] for _, spec in runtime.started
    ]
    assert modes == [["writable"], ["overlay"], ["overlay"], ["overlay"]]


async def test_a_failing_setup_refuses_the_proof_with_its_output_and_drops_the_checkout() -> None:
    proving = Proving(ScriptedSteps(StepFailed("npm ERR! missing lockfile", 1)))
    proving.tree.setup = Setup(command=("npm", "ci"))
    assert await proving.confirm() == ProofRefused(
        "The project's setup failed, so your proof couldn't run:\n\nnpm ERR! missing lockfile"
    )
    assert proving.steps.commands == [("npm", "ci")]
    assert proving.checkouts.dropped == [FRESH]


async def test_a_step_the_system_killed_runs_again() -> None:
    proving = Proving(ScriptedSteps(StepKilled("Killed")))
    assert isinstance(await proving.confirm(), ConfirmedProof)
    assert proving.steps.commands == [PYTEST] * 4
    assert any(isinstance(event, Notice) for event in proving.events)


async def test_the_runs_hold_one_check_slot_from_setup_to_the_last_run() -> None:
    steps = ScriptedSteps()
    steps.gate = asyncio.Event()
    proving = Proving(steps)
    confirming = asyncio.create_task(proving.confirm())
    await eventually(lambda: len(steps.runs) == 1)
    assert proving.slots.taken == 1
    steps.gate.set()
    await confirming
    assert proving.slots.taken == 0


async def test_a_proof_waits_for_a_check_slot() -> None:
    proving = Proving(ScriptedSteps())
    other = CheckSeat(lambda: proving.slots, "other", lambda: BACKGROUND)
    async with other.hold():
        confirming = asyncio.create_task(proving.confirm())
        await eventually(lambda: proving.slots.waiting == 1)
        assert proving.steps.runs == []
    assert isinstance(await confirming, ConfirmedProof)


async def test_a_cancelled_confirmation_drops_its_checkout() -> None:
    steps = ScriptedSteps()
    steps.gate = asyncio.Event()
    proving = Proving(steps)
    confirming = asyncio.create_task(proving.confirm())
    await eventually(lambda: len(steps.runs) == 1)
    confirming.cancel()
    with pytest.raises(asyncio.CancelledError):
        await confirming
    assert proving.checkouts.dropped == [FRESH]
    assert proving.slots.taken == 0


async def test_a_rule_runs_over_the_project_then_on_its_flag_and_accept_examples() -> None:
    flagged = StepFailed("src/app.py:1:1: B006", 1)
    steps = ScriptedSteps(flagged, StepFailed("spec/lint/flag.py:1:1: B006", 1), StepPassed("ok"))
    proving = Proving(steps)
    confirmed = await proving.confirm(RULE)
    assert isinstance(confirmed, ConfirmedProof)
    assert confirmed.output == flagged.output
    assert set(confirmed.files) == set(RULE_FILES)
    assert steps.commands == [
        RULE_COMMAND,
        (*RULE_COMMAND, "spec/lint/flag.py"),
        (*RULE_COMMAND, "spec/lint/accept.py"),
    ]
    assert proving.checkouts.dropped == [FRESH]


async def test_a_rule_naming_the_place_under_the_checkout_it_ran_in_is_confirmed() -> None:
    flagged = StepFailed(f"{FRESH}/src/app.py\n  1:1  error  X  no-x", 1)
    steps = ScriptedSteps(flagged, StepFailed("spec/lint/flag.py:1:1: B006", 1), StepPassed("ok"))
    proving = Proving(steps)
    confirmed = await proving.confirm(RULE)
    assert isinstance(confirmed, ConfirmedProof)
    assert {root for _, root in steps.runs} == {FRESH}


async def test_a_rule_naming_the_place_under_another_checkout_is_refused() -> None:
    flagged = StepFailed(f"{CHECKOUTS}/ws/proof-8/src/app.py:1:1: B006", 1)
    steps = ScriptedSteps(flagged, StepFailed("spec/lint/flag.py:1:1: B006", 1), StepPassed("ok"))
    assert await Proving(steps).confirm(RULE) == ProofRefused(
        "The rule failed over the project without naming src/app.py."
    )


async def test_a_rule_whose_accept_example_fails_is_refused() -> None:
    flagged = StepFailed("src/app.py:1:1: B006", 1)
    proving = Proving(ScriptedSteps(flagged, flagged, flagged))
    assert await proving.confirm(RULE) == ProofRefused(
        "The rule flagged its accept example, which it must pass."
    )


async def test_a_rule_run_with_a_failing_setup_is_refused() -> None:
    proving = Proving(ScriptedSteps(StepFailed("no lockfile", 1)))
    proving.tree.setup = Setup(command=("npm", "ci"))
    refused = await proving.confirm(RULE)
    assert isinstance(refused, ProofRefused)
    assert refused.reason.startswith("The project's setup failed")


async def test_a_ruff_rule_without_ignore_noqa_is_refused_before_anything_runs() -> None:
    proving = Proving(ScriptedSteps())
    refused = await proving.confirm(ProofByRule("F3", RULE_FILES, ("ruff", "check"), "src/app.py"))
    assert refused == ProofRefused(
        "Your rule's command runs Ruff, so it must ignore suppression comments: add --ignore-noqa."
    )
    assert proving.checkouts.made == []


@pytest.mark.parametrize(
    "files",
    [
        ("spec/bug-regression/test_absent.py",),
        ("src/app.py",),
    ],
)
async def test_files_that_cant_be_the_proof_are_refused_before_anything_runs(
    files: tuple[str, ...],
) -> None:
    proving = Proving(ScriptedSteps())
    refused = await proving.confirm(ProofByTest("F2", files, PYTEST))
    assert isinstance(refused, ProofRefused)
    assert proving.checkouts.made == []
    assert proving.steps.runs == []


@pytest.mark.parametrize(
    ("attachment", "refusal"),
    [
        (
            ProofByTest("F2", ("node_modules",), PYTEST),
            "node_modules isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            ProofByRule("F3", ("build",), RULE_COMMAND, "src/app.py"),
            "build isn't in spec/lint/, where a rule's files go.",
        ),
    ],
)
async def test_paths_outside_the_kinds_folder_are_refused_without_reading_the_copy(
    attachment: ProofAttachment, refusal: str
) -> None:
    proving = Proving(ScriptedSteps())
    assert await proving.confirm(attachment) == ProofRefused(refusal)
    assert proving.checkouts.asked == []


async def test_a_configured_spec_folder_is_where_a_proofs_files_must_go() -> None:
    proving = Proving(ScriptedSteps(), spec_folder="checks")
    assert await proving.confirm() == ProofRefused(
        f"{TEST_FILE} isn't in checks/bug-regression/, where a test's files go."
    )
    assert proving.checkouts.asked == []


async def test_a_file_tracked_at_the_reviewed_commit_is_refused_without_reading_the_copy() -> None:
    proving = Proving(ScriptedSteps())
    proving.tree.tracked[COMMIT] = ["src/app.py", "spec/orbit.toml", TEST_FILE]
    assert await proving.confirm() == ProofRefused(
        f"{TEST_FILE} is already in the repository at the reviewed commit; a proof adds new files."
    )
    assert proving.checkouts.asked == []


async def test_a_directory_in_the_kinds_folder_is_refused_as_missing_and_runs_nothing() -> None:
    proving = Proving(ScriptedSteps())
    deps = "spec/bug-regression/node_modules"
    proving.checkouts.copy_changes[COPY][f"{deps}/left-pad/index.js"] = "module.exports = 1\n"
    refused = await proving.confirm(ProofByTest("F2", (TEST_FILE, deps), PYTEST))
    assert refused == ProofRefused(f"{deps} isn't among your copy's new files.")
    assert proving.checkouts.made == []
    assert proving.steps.runs == []


async def test_a_workspace_whose_steps_are_refused_refuses_the_proof() -> None:
    proving = Proving(ScriptedSteps(), StepImages())
    assert await proving.confirm() == ProofRefused(word_work_refusal(NOT_A_REPOSITORY))
    assert proving.checkouts.made == []


async def test_git_failing_to_read_the_copy_raises() -> None:
    proving = Proving(ScriptedSteps())
    proving.checkouts.read_failure = "fatal: bad object"
    with pytest.raises(TreeFailed, match="bad object"):
        await proving.confirm()


async def test_confirming_asks_the_copy_only_for_the_proofs_own_files() -> None:
    proving = Proving(ScriptedSteps())
    await proving.confirm(RULE)
    assert proving.checkouts.asked == [(COPY, RULE_FILES)]


async def test_files_past_the_cap_are_refused_with_their_size_and_run_nothing() -> None:
    proving = Proving(ScriptedSteps())
    proving.checkouts.copy_changes[COPY][TEST_FILE] = "x" * (MAX_PROOF_BYTES + 1)
    assert await proving.confirm() == ProofRefused(word_proof_size(MAX_PROOF_BYTES + 1))
    assert proving.checkouts.made == []
    assert proving.steps.runs == []


def confirmed_test(files: Mapping[str, str] | None = None) -> ConfirmedProof:
    return ConfirmedProof(TEST, COMMIT, files or {TEST_FILE: "assert False\n"}, "1 failed")


async def test_keeping_a_proof_saves_it_with_its_session_review_and_finding() -> None:
    proving = Proving(ScriptedSteps())
    assert await proving.runs.keep("batch-3", "F2", confirmed_test())
    assert list(proving.store.finding_proofs.values()) == [
        Proof(
            session_id="session-1",
            review="batch-3",
            finding="F2",
            commit=COMMIT,
            kind="test",
            files={TEST_FILE: "assert False\n"},
            command=PYTEST,
            place=None,
            note="The empty line.",
            output="1 failed",
            at=AT,
        )
    ]


async def test_a_proof_that_cant_be_saved_halts_the_session() -> None:
    proving = Proving(ScriptedSteps())
    proving.store.finding_proof_failure = "disk full"
    assert not await proving.runs.keep("batch-3", "F2", confirmed_test())
    assert proving.halt.failures == [(FailedWrite.PROOFS, "disk full")]


async def test_nothing_is_saved_while_the_session_is_halted() -> None:
    proving = Proving(ScriptedSteps())
    proving.halt.failures.append((FailedWrite.EVENT_LOG, "disk full"))
    assert not await proving.runs.keep("batch-3", "F2", confirmed_test())
    assert proving.store.finding_proofs == {}


async def test_giving_a_task_marks_only_the_confirmed_proofs_of_the_findings_in_one_write() -> None:
    proving = Proving(ScriptedSteps())
    for review, finding in (("batch-3", "F2"), ("batch-3", "F4"), ("batch-2", "F2")):
        await proving.runs.keep(review, finding, confirmed_test())
    await proving.runs.keep("batch-3", "F3", confirmed_test())
    proving.store.finding_proofs[4] = replace(proving.store.finding_proofs[4], state="retired")
    await proving.store.save_proof(replace(proving.store.finding_proofs[1], session_id="other"))

    await proving.runs.give_task("batch-3", ("F2", "F3"), "9")

    filed = [(p.review, p.finding, p.task) for p in proving.store.finding_proofs.values()]
    assert filed == [
        ("batch-3", "F2", "9"),
        ("batch-3", "F4", None),
        ("batch-2", "F2", None),
        ("batch-3", "F3", None),
        ("batch-3", "F2", None),
    ]
    assert proving.store.proof_task_writes == 1


async def test_giving_a_task_no_findings_writes_nothing() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())

    await proving.runs.give_task("batch-3", (), "9")

    assert proving.store.proof_task_writes == 0


async def test_proofs_that_cant_be_given_their_task_halt_the_session() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.store.proof_task_failure = "disk full"

    await proving.runs.give_task("batch-3", ("F2",), "9")

    assert proving.halt.failures == [(FailedWrite.PROOFS, "disk full")]
    assert [proof.task for proof in proving.store.finding_proofs.values()] == [None]


async def test_no_proof_is_given_a_task_while_the_session_is_halted() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.halt.failures.append((FailedWrite.EVENT_LOG, "disk full"))

    await proving.runs.give_task("batch-3", ("F2",), "9")

    assert [proof.task for proof in proving.store.finding_proofs.values()] == [None]


def filed_group(*findings: Finding) -> ReviewGroup:
    job = ReviewJob(commits=(COMMIT,), round=0, kind=CommitReview(reviewed=("1",)))
    return ReviewGroup(job, lenses=("2",), ended=("2",), findings=findings, stage="merging")


FILED = Finding(
    id="F2",
    role="bugs-reviewer",
    title="Crash on empty input",
    body="Why.",
    severity="normal",
    kind=OTHER_KIND,
    reported_in="2",
    proof="proven",
    outcome="filed",
    task="9",
)


async def test_proofs_of_proven_findings_filed_before_a_restart_are_given_their_tasks() -> None:
    proving = Proving(ScriptedSteps())
    for review, finding in (("batch-3", "F2"), ("batch-3", "F3"), ("batch-3", "F4")):
        await proving.runs.keep(review, finding, confirmed_test())
    await proving.runs.keep("batch-4", "F2", confirmed_test())
    groups = {
        "batch-3": filed_group(
            FILED,
            replace(FILED, id="F3", outcome="merged"),
            replace(FILED, id="F4", proof="unproven"),
        ),
        "batch-4": filed_group(replace(FILED, outcome="undecided", task=None)),
    }

    await proving.runs.give_filed(groups)

    filed = [(p.review, p.finding, p.task) for p in proving.store.finding_proofs.values()]
    assert filed == [
        ("batch-3", "F2", "9"),
        ("batch-3", "F3", "9"),
        ("batch-3", "F4", None),
        ("batch-4", "F2", None),
    ]
    assert proving.store.proof_task_writes == 1


async def test_a_task_being_given_its_proofs_after_a_restart_is_read_once_they_are() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.store.proof_task_gate = asyncio.Event()
    giving = asyncio.create_task(proving.runs.give_filed({"batch-3": filed_group(FILED)}))
    await eventually(lambda: proving.store.proof_task_writes == 1)

    reading = asyncio.create_task(proving.carries.wait_for(("9",)))
    await asyncio.sleep(0)
    assert not reading.done()
    proving.store.proof_task_gate.set()

    async with asyncio.timeout(5):
        await giving
        await reading


async def test_retrying_gives_filed_proofs_their_tasks_while_the_session_is_halted() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.halt.failures.append((FailedWrite.PROOFS, "disk full"))
    retry = proving.runs.make_retry(lambda: {"batch-3": filed_group(FILED)})

    assert retry.write == FailedWrite.PROOFS
    assert await retry.retry() is None
    assert [proof.task for proof in proving.store.finding_proofs.values()] == ["9"]
    assert proving.store.proof_task_writes == 1


async def test_a_retry_whose_write_still_fails_returns_the_error_without_halting_again() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.store.proof_task_failure = "still full"
    retry = proving.runs.make_retry(
        lambda: {"batch-3": filed_group(FILED), "batch-4": filed_group(replace(FILED, task="10"))}
    )

    error = await retry.retry()

    assert str(error) == "still full"
    assert proving.halt.failures == []
    assert proving.store.proof_task_writes == 1


async def test_retrying_reads_the_groups_as_it_retries() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    groups: dict[str, ReviewGroup] = {}
    retry = proving.runs.make_retry(lambda: groups)
    groups["batch-3"] = filed_group(FILED)

    await retry.retry()

    assert [proof.task for proof in proving.store.finding_proofs.values()] == ["9"]


async def test_retrying_without_proven_filings_writes_nothing() -> None:
    proving = Proving(ScriptedSteps())
    retry = proving.runs.make_retry(
        lambda: {"batch-3": filed_group(replace(FILED, proof="unproven"))}
    )

    assert await retry.retry() is None
    assert proving.store.proof_task_writes == 0


async def test_a_task_being_given_its_proofs_on_a_retry_is_read_once_they_are() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.store.proof_task_gate = asyncio.Event()
    retry = proving.runs.make_retry(lambda: {"batch-3": filed_group(FILED)})
    retrying = asyncio.create_task(retry.retry())
    await eventually(lambda: proving.store.proof_task_writes == 1)

    reading = asyncio.create_task(proving.carries.wait_for(("9",)))
    await asyncio.sleep(0)
    assert not reading.done()
    proving.store.proof_task_gate.set()

    async with asyncio.timeout(5):
        assert await retrying is None
        await reading


async def test_proofs_filed_before_a_restart_are_not_given_while_the_session_is_halted() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.halt.failures.append((FailedWrite.EVENT_LOG, "disk full"))

    await proving.runs.give_filed({"batch-3": filed_group(FILED)})

    assert proving.store.proof_task_writes == 0


async def test_proofs_filed_before_a_restart_that_cant_be_given_halt_the_session() -> None:
    proving = Proving(ScriptedSteps())
    await proving.runs.keep("batch-3", "F2", confirmed_test())
    proving.store.proof_task_failure = "disk full"

    await proving.runs.give_filed({"batch-3": filed_group(FILED)})

    assert proving.halt.failures == [(FailedWrite.PROOFS, "disk full")]


def unmarked(steps: ScriptedSteps) -> Proving:
    proving = Proving(steps)
    proving.tree.tracked[FakeTree.base] = []
    return proving


FOLDER_TEST = replace(TEST, folder_command=FOLDER_PYTEST)
FOLDER_RULE = replace(RULE, folder_command=FOLDER_RUFF)


async def test_a_proof_without_a_folder_command_none_is_known_for_is_refused_running_nothing() -> (
    None
):
    proving = unmarked(ScriptedSteps())
    refusal = await proving.confirm()
    assert isinstance(refusal, ProofRefused)
    assert refusal.reason.startswith("No command runs spec/bug-regression/ yet, so give")
    assert proving.checkouts.made == []


async def test_a_folder_command_the_bases_marker_already_has_is_refused_running_nothing() -> None:
    proving = Proving(ScriptedSteps())
    assert await proving.confirm(FOLDER_TEST) == ProofRefused(
        "The spec folder already runs bug-regression with uv run pytest spec/bug-regression;"
        " leave folder_command out."
    )
    assert proving.checkouts.made == []


async def test_the_marker_is_read_at_the_base_not_the_reviewed_commit() -> None:
    proving = Proving(ScriptedSteps())
    await proving.confirm()
    assert (FakeTree.base, ("spec/orbit.toml",)) in proving.tree.asked_read


async def test_a_folder_command_another_confirmed_proof_gave_is_known() -> None:
    proving = unmarked(ScriptedSteps())
    await proving.store.save_proof(proof_giving(FOLDER_PYTEST))
    assert isinstance(await proving.confirm(), ConfirmedProof)
    assert isinstance(await unmarked_with_proof().confirm(FOLDER_TEST), ProofRefused)


def proof_giving(folder_command: tuple[str, ...], path: str = "spec/bug-regression/t.py") -> Proof:
    return replace(
        confirmed_proof(),
        files={path: "assert False\n"},
        folder_command=folder_command,
    )


def confirmed_proof() -> Proof:
    return Proof(
        session_id="session-1",
        review="batch-1",
        finding="F1",
        commit=COMMIT,
        kind="test",
        files={TEST_FILE: "assert False\n"},
        command=PYTEST,
        place=None,
        note="",
        output="1 failed",
        at=AT,
    )


def unmarked_with_proof() -> Proving:
    proving = unmarked(ScriptedSteps())
    proving.store.finding_proofs[1] = proof_giving(FOLDER_PYTEST)
    return proving


async def test_a_retired_proofs_folder_command_isnt_known() -> None:
    proving = unmarked(ScriptedSteps())
    proving.store.finding_proofs[1] = replace(proof_giving(FOLDER_PYTEST), state="retired")
    assert isinstance(await proving.confirm(), ProofRefused)


async def test_a_given_folder_command_runs_once_after_the_tests_runs_in_the_same_checkout() -> None:
    proving = unmarked(ScriptedSteps())
    confirmed = await proving.confirm(FOLDER_TEST)
    assert isinstance(confirmed, ConfirmedProof)
    assert proving.steps.commands == [*[PYTEST] * 3, FOLDER_PYTEST]
    assert {root for _, root in proving.steps.runs} == {FRESH}
    assert proving.checkouts.made == [(FRESH, COMMIT)]


async def test_a_folder_command_that_passes_on_the_proof_is_refused() -> None:
    proving = unmarked(ScriptedSteps(ASSERTED, ASSERTED, ASSERTED, StepPassed("3 passed")))
    assert await proving.confirm(FOLDER_TEST) == ProofRefused(
        "Your folder_command doesn't fail as your proof does: The test passed at c0ffee1, so it"
        " doesn't show the bug."
    )
    assert proving.checkouts.dropped == [FRESH]


async def test_a_proof_refused_on_its_own_runs_is_refused_for_them_not_its_folder_command() -> None:
    proving = unmarked(ScriptedSteps(StepPassed("1 passed"), *[StepPassed("1 passed")] * 3))
    assert await proving.confirm(FOLDER_TEST) == ProofRefused(
        "The test passed at c0ffee1, so it doesn't show the bug."
    )


async def test_a_rules_folder_command_runs_after_its_examples_and_must_name_the_place() -> None:
    flagged = StepFailed("src/app.py:1:1: B006", 1)
    example = StepFailed("spec/lint/flag.py:1:1: B006", 1)
    passing = unmarked(ScriptedSteps(flagged, example, StepPassed("ok"), flagged))
    assert isinstance(await passing.confirm(FOLDER_RULE), ConfirmedProof)
    assert passing.steps.commands[3] == FOLDER_RUFF
    missing = unmarked(ScriptedSteps(flagged, example, StepPassed("ok"), example))
    assert await missing.confirm(FOLDER_RULE) == ProofRefused(
        "Your folder_command doesn't fail as your proof does: The rule failed over the project"
        " without naming src/app.py."
    )


async def test_a_path_another_confirmed_proof_of_the_session_uses_is_refused_running_nothing() -> (
    None
):
    proving = Proving(ScriptedSteps())
    proving.store.finding_proofs[1] = confirmed_proof()
    assert await proving.confirm() == ProofRefused(
        f"{TEST_FILE} is another proof's; pick another name."
    )
    assert proving.checkouts.made == []


async def test_the_sessions_proofs_that_cant_be_read_refuse_the_proof() -> None:
    proving = Proving(ScriptedSteps())
    proving.store.proofs_read_failure = "disk gone"
    assert await proving.confirm() == ProofRefused(
        "Orbit couldn't read the session's other proofs: disk gone"
    )


async def test_keeping_a_proof_saves_its_folder_command() -> None:
    proving = Proving(ScriptedSteps())
    confirmed = replace(confirmed_test(), attachment=FOLDER_TEST)
    assert await proving.runs.keep("batch-3", "F2", confirmed)
    [proof] = proving.store.finding_proofs.values()
    assert proof.folder_command == FOLDER_PYTEST


VARIANT_FILE = "spec/bug-regression/test_parse_edge.py"
VARIANT_TEXT = "def test_parse_edge():\n    assert parse('\\n') == 3\n"
HIDDEN = replace(TEST, hidden=(VARIANT_FILE,))
HIDDEN_CHECKOUT = f"{CHECKOUTS}/ws/hidden-7"
PROXIED = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128"}


async def find_proxied() -> Mapping[str, str]:
    return PROXIED


class VariantProving:
    """:class:`Proving` whose copy also holds a hidden variant, its step containers started by
    :attr:`runtime` with test Podman and the gateway's variables, its variants' copies written
    by :attr:`spec_copies`."""

    def __init__(self, steps: ScriptedSteps) -> None:
        self.runtime = LocalRuntime()
        self.checkouts = FakeCheckouts()
        self.spec_copies = FakeSpecCopies()
        record = prove_habitat("ws", None, ("Dockerfile",))
        site = ContainerSite(
            RunSite(self.runtime, addresses=RunAddresses()),
            "ws",
            LOCAL_MIRROR,
            lambda: record,
            self.checkouts,
            find_proxied,
            "test-podman",
            spec_copies=self.spec_copies,
        )
        self.proving = Proving(steps, StepImages(site))
        self.proving.checkouts.copy_changes[COPY][VARIANT_FILE] = VARIANT_TEXT
        self.steps = steps

    async def confirm(self) -> ConfirmedProof | ProofRefused:
        return await self.proving.confirm(HIDDEN)

    def specs_binding(self, source: str) -> list[ContainerSpec]:
        return [
            spec
            for _, spec in self.runtime.started
            if any(bind.source == source for bind in spec.binds)
        ]


async def test_a_hidden_variant_failing_three_times_is_confirmed_with_the_proof() -> None:
    variant = VariantProving(ScriptedSteps())

    confirmed = await variant.confirm()

    assert isinstance(confirmed, ConfirmedProof)
    assert confirmed.hidden == {VARIANT_FILE: VARIANT_TEXT}
    assert confirmed.files == {TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"}
    assert variant.steps.commands == [PYTEST] * 6
    assert [root for _, root in variant.steps.runs] == [FRESH] * 3 + [HIDDEN_CHECKOUT] * 3


async def test_a_hidden_variant_runs_in_its_own_checkout_holding_none_of_its_files() -> None:
    variant = VariantProving(ScriptedSteps())

    await variant.confirm()

    assert variant.checkouts.made == [(FRESH, COMMIT), (HIDDEN_CHECKOUT, COMMIT)]
    written = variant.proving.checkouts.written
    assert [path for path, _ in written] == [FRESH, HIDDEN_CHECKOUT]
    assert all(VARIANT_FILE not in files for _, files in written)
    assert [path for path, _, _ in variant.spec_copies.variants] == variant.checkouts.workrooms
    assert [(source, found) for _, source, found in variant.spec_copies.variants] == [
        (f"{HIDDEN_CHECKOUT}/spec", HiddenVariant("F2", "spec", {VARIANT_FILE: VARIANT_TEXT}))
    ]
    assert set(variant.checkouts.dropped) == {
        FRESH,
        HIDDEN_CHECKOUT,
        *variant.checkouts.workrooms,
    }


async def test_a_hidden_variants_three_runs_share_one_copy_dropped_after_the_last() -> None:
    variant = VariantProving(ScriptedSteps())

    await variant.confirm()

    [copy] = variant.checkouts.workrooms
    assert len(variant.spec_copies.variants) == 1
    assert len(variant.specs_binding(copy)) == 3
    assert variant.checkouts.dropped.count(copy) == 1
    assert variant.checkouts.dropped[-2:] == [copy, HIDDEN_CHECKOUT]


async def test_a_killed_hidden_variant_run_runs_again_over_the_same_copy() -> None:
    variant = VariantProving(ScriptedSteps(ASSERTED, ASSERTED, ASSERTED, StepKilled("Killed")))

    assert isinstance(await variant.confirm(), ConfirmedProof)

    [copy] = variant.checkouts.workrooms
    assert variant.steps.commands == [PYTEST] * 7
    assert len(variant.spec_copies.variants) == 1
    assert len(variant.specs_binding(copy)) == 4
    assert copy in variant.checkouts.dropped


class HeldHiddenSteps(ScriptedSteps):
    """:class:`ScriptedSteps` whose runs in the hidden variant's checkout never end."""

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        if root == HIDDEN_CHECKOUT:
            await asyncio.Event().wait()
        return outcome


async def test_a_cancelled_hidden_variant_run_drops_its_copy() -> None:
    steps = HeldHiddenSteps()
    variant = VariantProving(steps)
    confirming = asyncio.create_task(variant.confirm())
    await eventually(lambda: len(steps.runs) == 4)

    confirming.cancel()
    with pytest.raises(asyncio.CancelledError):
        await confirming

    [copy] = variant.checkouts.workrooms
    assert copy in variant.checkouts.dropped
    assert HIDDEN_CHECKOUT in variant.checkouts.dropped


def describe_isolation(specs: list[ContainerSpec]) -> set[tuple[object, ...]]:
    return {(spec.network, spec.test_access, tuple(spec.env.items())) for spec in specs}


def list_bound(specs: list[ContainerSpec], sources: list[str]) -> list[tuple[str, str]]:
    binds = (bind for spec in specs for bind in spec.binds)
    return [(bind.target, bind.mode) for bind in binds if bind.source in sources]


async def test_a_hidden_variants_runs_are_sealed_with_its_copy_bound_there_alone() -> None:
    variant = VariantProving(ScriptedSteps())

    await variant.confirm()

    copies = variant.checkouts.workrooms
    sealed = [spec for copy in copies for spec in variant.specs_binding(copy)]
    assert len(sealed) == 3
    assert describe_isolation(sealed) == {("none", "none", ())}
    assert list_bound(sealed, copies) == [(f"{HIDDEN_CHECKOUT}/spec", "read-only")] * 3
    shared = [spec for _, spec in variant.runtime.started if spec not in sealed]
    assert describe_isolation(shared) == {(RunNetwork("ws"), "test-podman", tuple(PROXIED.items()))}
    assert list_bound(shared, copies) == []


async def test_a_hidden_variant_that_passes_at_the_reviewed_commit_is_refused_saying_so() -> None:
    variant = VariantProving(ScriptedSteps(ASSERTED, ASSERTED, ASSERTED, StepPassed("1 passed")))

    refused = await variant.confirm()

    assert refused == ProofRefused(
        "Your hidden variant doesn't fail as your proof must: The test passed on run 1 of 3: it's"
        " flaky."
    )
    assert HIDDEN_CHECKOUT in variant.checkouts.dropped


async def test_a_hidden_variant_passing_every_run_is_refused_as_not_showing_the_bug() -> None:
    passed = StepPassed("1 passed")
    variant = VariantProving(ScriptedSteps(ASSERTED, ASSERTED, ASSERTED, passed, passed, passed))

    assert await variant.confirm() == ProofRefused(
        "Your hidden variant doesn't fail as your proof must: The test passed at c0ffee1, so it"
        " doesn't show the bug."
    )


async def test_a_proof_that_passes_never_runs_its_hidden_variant() -> None:
    variant = VariantProving(ScriptedSteps(StepPassed("1 passed")))

    assert isinstance(await variant.confirm(), ProofRefused)
    assert variant.checkouts.made == [(FRESH, COMMIT)]


async def test_a_hidden_variant_whose_setup_fails_is_refused_as_the_variants() -> None:
    variant = VariantProving(ScriptedSteps(StepPassed("installed")))
    variant.proving.tree.setup = Setup(command=("npm", "ci"))
    variant.steps.outcomes = [StepPassed("installed"), ASSERTED, ASSERTED, ASSERTED]
    variant.steps.outcomes.append(StepFailed("npm ERR! gone", 1))

    refused = await variant.confirm()

    assert refused == ProofRefused(
        "Your hidden variant doesn't fail as your proof must: The project's setup failed, so"
        " your proof couldn't run:\n\nnpm ERR! gone"
    )


async def test_a_hidden_variant_whose_copy_cant_be_written_is_refused_with_why() -> None:
    variant = VariantProving(ScriptedSteps())
    variant.spec_copies.variant_failure = "disk full"

    assert await variant.confirm() == ProofRefused("disk full")
    assert HIDDEN_CHECKOUT in variant.checkouts.dropped
    assert variant.checkouts.workrooms[0] in variant.checkouts.dropped


async def test_a_hidden_variant_is_kept_with_its_proof() -> None:
    variant = VariantProving(ScriptedSteps())
    confirmed = await variant.confirm()
    assert isinstance(confirmed, ConfirmedProof)

    assert await variant.proving.runs.keep("batch-1", "F2", confirmed)

    [kept] = variant.proving.store.finding_proofs.values()
    assert kept.hidden == {VARIANT_FILE: VARIANT_TEXT}
    assert dict(kept.files) == confirmed.files
