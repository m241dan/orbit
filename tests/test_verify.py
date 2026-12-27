import pytest

from orbit.agent.application.ports import (
    ContainerPlace,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import (
    CheckedStep,
    Claim,
    Verification,
    Verifier,
    convert_missing,
    first_failure,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree
from orbit.agent.domain.verification import (
    HEAD_CHARACTERS,
    KILL_RETRIES,
    MAX_OUTPUT_CHARACTERS,
    FallbackFixes,
    FixTarget,
    Killed,
    StepFailed,
    StepFailure,
    StepKilled,
    StepOutcome,
    StepPassed,
    StepProgress,
    StepReport,
    StepsPicked,
    VerificationStep,
    VerifiedAs,
    choose_verified_as,
    failure_reason,
    failure_report,
    fix_prompt,
    may_change_files,
    skip_reason,
    step_list,
    steps_note,
    trim_output,
    word_step_reply,
)
from orbit.execution import ignore_awaited
from orbit.protocol import (
    Event,
    Settings,
    StepState,
    StepStatus,
    TaskSpec,
    VerificationChanged,
    WorkspaceLevel,
)
from orbit.wording import OUTPUT_CUT_MARK
from tests.agent_fakes import (
    FakeWriteTree,
    Steps,
    local_step_images,
    python_step,
    step_outcome,
)


def task(level: WorkspaceLevel = "read") -> TaskSpec:
    return TaskSpec(prompt="go", settings=Settings(workspace_level=level))


@pytest.mark.parametrize("level", ["read", "write", "shell"])
def test_tasks_at_any_level_but_none_can_change_files(level: WorkspaceLevel) -> None:
    assert may_change_files(task(level))


def test_tasks_at_no_level_cant_change_files() -> None:
    assert not may_change_files(task("none"))


def test_tasks_at_no_level_skip_verification() -> None:
    assert skip_reason(task("none"), NotTaken(), NotTaken()) == "tools_off"


def test_a_write_task_is_verified() -> None:
    assert skip_reason(task("write"), "before", "after") is None


def test_a_task_with_tool_access_off_from_an_older_peer_skips_verification() -> None:
    older = TaskSpec(prompt="go", settings=Settings(tool_access="off"))
    assert skip_reason(older, NotTaken(), NotTaken()) == "tools_off"


def test_tasks_that_leave_the_tree_alone_skip_verification() -> None:
    assert skip_reason(task(), "tree", "tree") == "no_changes"


def test_tasks_that_change_the_tree_are_verified() -> None:
    assert skip_reason(task(), "before", "after") is None


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (GitFailed(), GitFailed()),
        (GitFailed(), NotTaken()),
        ("tree", GitFailed()),
        (NotTaken(), NotTaken()),
        ("tree", NotTaken()),
    ],
)
def test_tasks_are_verified_when_the_tree_cannot_be_read(before: Tree, after: Tree) -> None:
    assert skip_reason(task(), before, after) is None


def test_a_fix_that_leaves_the_tree_alone_is_still_verified() -> None:
    assert skip_reason(task(), "tree", "tree", verified_as="fix") is None


@pytest.mark.parametrize(
    "picked", ["some", "none_configured", "none_matched"], ids=["some", "none", "unmatched"]
)
def test_a_task_carrying_proofs_is_verified_even_unchanged_and_without_steps(
    picked: StepsPicked,
) -> None:
    assert skip_reason(task(), "tree", "tree", verified_as="carrying_proofs", picked=picked) is None


def test_a_task_carrying_proofs_with_tools_off_skips_verification() -> None:
    reason = skip_reason(task("none"), NotTaken(), NotTaken(), verified_as="carrying_proofs")

    assert reason == "tools_off"


PROOF_STEP = VerificationStep(name="Proof F1 of batch-1", command=("uv", "run", "pytest"))


@pytest.mark.parametrize(
    ("fixes", "proofs", "verified_as"),
    [
        (None, (), "task"),
        ("1", (), "fix"),
        (None, (PROOF_STEP,), "carrying_proofs"),
        ("1", (PROOF_STEP,), "carrying_proofs"),
    ],
)
def test_a_task_is_verified_as_carrying_proofs_whenever_it_carries_one(
    fixes: str | None, proofs: tuple[VerificationStep, ...], verified_as: VerifiedAs
) -> None:
    assert choose_verified_as(fixes, proofs) == verified_as


def test_a_step_without_a_command_reports_only_its_output() -> None:
    step = VerificationStep(name="Spec folder", command=())

    assert failure_report(step, "  spec/a.py is in the spec folder.\n") == (
        "spec/a.py is in the spec folder."
    )


def test_a_fix_with_tools_off_skips_verification() -> None:
    assert skip_reason(task("none"), NotTaken(), NotTaken(), verified_as="fix") == "tools_off"


def test_tasks_without_steps_skip_verification() -> None:
    assert skip_reason(task(), "before", "after", picked="none_configured") == "no_steps"


def test_a_fix_without_steps_skips_verification() -> None:
    assert (
        skip_reason(task(), "tree", "tree", verified_as="fix", picked="none_configured")
        == "no_steps"
    )


def test_tasks_no_step_matches_skip_verification() -> None:
    assert skip_reason(task(), "before", "after", picked="none_matched") == "no_matching_steps"


def test_a_fix_no_step_matches_skips_verification() -> None:
    assert skip_reason(task(), "tree", "tree", verified_as="fix", picked="none_matched") == (
        "no_matching_steps"
    )


def test_other_skip_reasons_win_over_having_no_steps() -> None:
    assert (
        skip_reason(task("none"), NotTaken(), NotTaken(), picked="none_configured") == "tools_off"
    )
    assert skip_reason(task(), "tree", "tree", picked="none_configured") == "no_changes"


def test_fallback_fixes_follow_the_chain_per_step() -> None:
    attempts = FallbackFixes()
    assert not attempts.exhausted("1", "lint", 1)
    attempts.record("2", "1", "lint", "t0", None)
    assert attempts.exhausted("2", "lint", 1)
    assert not attempts.exhausted("1", "lint", 1)
    assert not attempts.exhausted("2", "types", 1)
    attempts.record("3", "2", "types", "t1", "1")
    assert attempts.exhausted("3", "lint", 1)
    assert attempts.exhausted("3", "types", 1)
    assert not attempts.exhausted("3", "lint", 2)


@pytest.mark.parametrize(
    ("before", "fixes", "start"),
    [
        ("t0", None, "t0"),
        (GitFailed(), None, GitFailed()),
        (NotTaken(), None, NotTaken()),
        ("t1", "0", NotTaken()),
    ],
)
def test_a_fix_of_an_unrecorded_task_starts_from_its_before_only_if_the_user_queued_it(
    before: Tree, fixes: str | None, start: Tree
) -> None:
    fallbacks = FallbackFixes()
    fallbacks.record("2", "1", "lint", before, fixes)

    assert fallbacks.find_target("2") == FixTarget("lint", start)
    assert fallbacks.find_target("1") is None


@pytest.mark.parametrize("before", ["t1", GitFailed(), NotTaken()])
def test_a_fix_of_a_recorded_fix_keeps_the_start_of_its_chain(before: Tree) -> None:
    fallbacks = FallbackFixes()
    fallbacks.record("2", "1", "lint", "t0", None)
    fallbacks.record("3", "2", "types", before, "1")

    assert fallbacks.find_target("3") == FixTarget("types", "t0")


def test_a_pair_fix_is_of_no_step_and_starts_where_the_parked_work_did() -> None:
    fallbacks = FallbackFixes()
    fallbacks.record_pair_fix("2", "c0")

    assert fallbacks.find_target("2") == FixTarget(None, "c0")
    assert not fallbacks.exhausted("2", "lint", 1)


def test_a_fix_of_a_pair_fix_keeps_the_start_of_the_parked_work() -> None:
    fallbacks = FallbackFixes()
    fallbacks.record_pair_fix("2", "c0")
    fallbacks.record("3", "2", "lint", "t1", "1")

    assert fallbacks.find_target("3") == FixTarget("lint", "c0")


def test_no_fixes_are_allowed_with_a_limit_of_zero() -> None:
    assert FallbackFixes().exhausted("1", "lint", 0)


def test_fix_prompt_names_the_step_command_and_output() -> None:
    step = VerificationStep(name="Unit tests", command=("uv", "run", "pytest", "-k", "a b"))
    prompt = fix_prompt(step, "FAILED test_x\n")

    first, *rest = prompt.splitlines()
    assert first == "Fix the failed verification step: Unit tests"
    body = "\n".join(rest)
    assert "uv run pytest -k 'a b'" in body
    assert "FAILED test_x" in body
    assert "leaving the check as strong as it was" in body


def test_fix_prompt_keeps_the_start_and_end_of_long_output() -> None:
    output = "HEAD" + "x" * MAX_OUTPUT_CHARACTERS + "TAIL"
    prompt = fix_prompt(python_step("", name="Unit tests"), output)
    kept = (
        "HEAD"
        + "x" * (HEAD_CHARACTERS - 4)
        + OUTPUT_CUT_MARK
        + "x" * (MAX_OUTPUT_CHARACTERS - HEAD_CHARACTERS - 4)
        + "TAIL"
    )
    assert kept in prompt
    assert "x" * (MAX_OUTPUT_CHARACTERS - 6) not in prompt


def test_short_output_is_quoted_whole_without_surrounding_whitespace() -> None:
    assert trim_output("  \nFAILED\n\n") == "FAILED"
    assert trim_output("x" * MAX_OUTPUT_CHARACTERS) == "x" * MAX_OUTPUT_CHARACTERS


def test_a_failure_reason_names_the_step_and_reports_it_in_full() -> None:
    step = VerificationStep(name="Unit tests", command=("pytest",))
    output = "FAILED " + "x" * MAX_OUTPUT_CHARACTERS
    reason, detail = failure_reason(step, output)
    assert reason == "Unit tests failed"
    assert detail == failure_report(step, output)
    assert OUTPUT_CUT_MARK in detail


def test_a_failure_after_a_rebase_says_so() -> None:
    step = VerificationStep(name="Lint", command=("ruff", "check"))
    assert failure_reason(step, "E501", rebased=True) == (
        "Lint failed after rebasing",
        failure_report(step, "E501"),
    )


@pytest.mark.parametrize(
    ("outcome", "reply"),
    [
        (
            StepPassed("collected 3 items\n\n" + "." * 50 + "\n\n3 passed in 0.1s\n"),
            "Unit tests: passed (3 passed in 0.1s)",
        ),
        (StepPassed("\n"), "Unit tests: passed"),
        (StepFailed(" 1 failed\n"), "Unit tests: failed\n\n1 failed"),
        (StepKilled(""), "Unit tests was killed, likely out of memory"),
    ],
)
def test_a_step_reply_words_its_outcome(outcome: StepOutcome, reply: str) -> None:
    step = VerificationStep(name="Unit tests", command=("pytest",))
    assert word_step_reply(step, outcome) == reply


async def test_first_failure_runs_steps_in_order_until_one_fails() -> None:
    steps = (python_step("", "a"), python_step("", "b"), python_step("", "c"))
    ran: list[str] = []
    progress: list[tuple[int, StepReport]] = []

    async def run_step(step: VerificationStep, root: str) -> StepOutcome:
        ran.append(f"{step.name}@{root}")
        return step_outcome(step.name != "b", f"{step.name} output")

    async def on_step(number: int, status: StepReport) -> None:
        progress.append((number, status))

    assert await first_failure(steps, run_step, "here", on_step) == StepFailure(
        steps[1], "b output"
    )
    assert ran == ["a@here", "b@here"]
    assert progress == [(0, "running"), (0, "passed"), (1, "running"), (1, "failed")]


async def test_first_failure_is_none_when_every_step_passes() -> None:
    async def run_step(step: VerificationStep, root: str) -> StepOutcome:
        return StepPassed("")

    assert await first_failure((python_step(""),), run_step, ".") is None
    assert await first_failure((), run_step, ".") is None


PASS_STEPS = (python_step("", "Lint"), python_step("", "Unit"), python_step("", "Web"))


async def run_a_pass(steps: Steps) -> tuple[tuple[VerificationStep, ...], tuple[CheckedStep, ...]]:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    trees = FakeWriteTree("tree-1", "tree-2", "tree-3")
    verifier = Verifier(Verification(steps, trees), lambda: PASS_STEPS, tasks, ignore_awaited)
    verifier.images = local_step_images()
    task_id = tasks.board.add(task("write"))
    run = await verifier.run_pass(task_id, "/work", ("start", "now"), None, Claim())
    return run.steps, run.checked


async def test_a_pass_runs_every_step_in_order_when_all_pass() -> None:
    steps = Steps(True, True, True)
    picked, checked = await run_a_pass(steps)
    assert picked == PASS_STEPS
    assert steps.runs == ["Lint", "Unit", "Web"]
    assert [(step.tree_before, step.tree_after) for step in checked] == [
        ("now", "tree-1"),
        ("tree-1", "tree-2"),
        ("tree-2", "tree-3"),
    ]
    assert all(isinstance(step.outcome, StepPassed) for step in checked)


async def test_a_pass_stops_at_the_first_step_that_fails() -> None:
    steps = Steps(True, False, True)
    picked, checked = await run_a_pass(steps)
    assert picked == PASS_STEPS
    assert steps.runs == ["Lint", "Unit"]
    assert [step.outcome for step in checked] == [
        step_outcome(True, "all good"),
        step_outcome(False, "1 test failed"),
    ]


async def test_a_pass_stops_at_the_first_step_that_is_killed() -> None:
    killed = StepKilled("out of memory")
    steps = Steps(*[killed] * (KILL_RETRIES + 1))
    _, checked = await run_a_pass(steps)
    assert steps.runs == ["Lint"] * (KILL_RETRIES + 1)
    assert [step.outcome for step in checked] == [killed]


def test_a_step_lacking_a_program_is_converted_to_its_failure_with_its_output() -> None:
    step = python_step("", "Tests")
    missing = MissingTool(step, "protoc", "sh: 1: protoc: not found\n")

    assert convert_missing(missing) == StepFailure(step, "sh: 1: protoc: not found\n")


def test_a_failure_a_killed_step_and_none_pass_through_conversion_unchanged() -> None:
    step = python_step("", "Tests")
    failure = StepFailure(step, "1 test failed")
    killed = Killed(step)

    assert convert_missing(failure) is failure
    assert convert_missing(killed) is killed
    assert convert_missing(None) is None


def test_a_setup_runs_as_a_step_named_setup() -> None:
    assert setup_step(Setup(command=("make",))) == VerificationStep("setup", ("make",))


def test_the_steps_note_lists_the_steps_each_task_must_pass() -> None:
    note = steps_note(("Ruff lint", "Unit tests, full coverage"))
    assert note.endswith("with these checks, in order: `Ruff lint`, `Unit tests, full coverage`.")
    assert "must" not in note


def test_a_step_list_puts_each_name_in_backticks() -> None:
    assert step_list(["Ruff lint", "Unit tests, full coverage"]) == (
        "`Ruff lint`, `Unit tests, full coverage`"
    )


def test_a_step_list_wraps_a_name_with_a_backtick_in_double_backticks() -> None:
    assert step_list(["a`b"]) == "`` a`b ``"


def test_a_step_list_of_no_steps_is_empty() -> None:
    assert step_list([]) == ""


def test_the_steps_note_says_when_nothing_verifies_tasks() -> None:
    assert "No verification steps" in steps_note(())


def step_statuses(progress: StepProgress) -> list[StepStatus]:
    return [step.status for step in progress.steps]


def test_step_progress_starts_with_every_step_pending() -> None:
    progress = StepProgress.of(["Unit tests", "Lint"])
    assert progress.steps == (StepState(name="Unit tests"), StepState(name="Lint"))
    assert progress.names == ("Unit tests", "Lint")
    assert StepProgress().steps == ()


def test_setting_a_step_leaves_the_progress_it_came_from_alone() -> None:
    progress = StepProgress.of(["Unit tests", "Lint"])
    assert step_statuses(progress.set(1, "failed")) == ["pending", "failed"]
    assert step_statuses(progress) == ["pending", "pending"]


def test_cancelling_marks_only_the_running_step_cancelled() -> None:
    progress = StepProgress.of(["Unit tests", "Lint"]).set(0, "passed").set(1, "running")
    assert step_statuses(progress.cancel_running()) == ["passed", "cancelled"]


def test_cancelling_with_no_step_running_changes_nothing() -> None:
    progress = StepProgress.of(["Unit tests"]).set(0, "passed")
    assert progress.cancel_running() == progress


def test_resetting_makes_every_step_pending_again() -> None:
    progress = StepProgress.of(["Unit tests", "Lint"]).set(0, "passed").set(1, "failed")
    assert progress.reset() == StepProgress.of(["Unit tests", "Lint"])


def test_skipping_marks_every_step_skipped() -> None:
    progress = StepProgress.of(["Unit tests", "Lint"]).set(0, "passed")
    assert step_statuses(progress.skip()) == ["skipped", "skipped"]


async def test_new_task_checks_replace_the_steps_and_their_progress_together() -> None:
    async def run_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        return StepPassed("")

    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    owned: list[tuple[VerificationStep, ...]] = [(python_step("", "old"),)]
    tasks = Tasks(TaskBoard(), publish)
    verifier = Verifier(Verification(run_step), lambda: owned[-1], tasks, publish)
    await verifier.reset()
    steps = (python_step("", "Lint"), python_step("", "Unit tests"))
    owned.append(steps)
    await verifier.use_steps()
    assert verifier.task_checks == steps
    assert verifier.step_names == ("Lint", "Unit tests")
    assert published[-1] == VerificationChanged(steps=verifier.progress.steps)
    assert verifier.progress == StepProgress.of(["Lint", "Unit tests"])


async def test_new_task_checks_tell_whoever_watches_once_they_are_reported() -> None:
    async def run_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        return StepPassed("")

    published: list[Event] = []
    told: list[int] = []

    async def publish(event: Event) -> None:
        published.append(event)

    owned: list[tuple[VerificationStep, ...]] = [()]
    tasks = Tasks(TaskBoard(), publish)
    verifier = Verifier(Verification(run_step), lambda: owned[-1], tasks, publish)
    verifier.steps_changed = lambda: told.append(len(published))
    owned.append((python_step("", "Lint"),))
    await verifier.use_steps()
    assert told == [1]
