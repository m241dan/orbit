import pytest

from orbit.agent.domain.checks import TestPathEntry
from orbit.agent.domain.fails_before import (
    NO_NEW_TEST,
    NO_SKIPS_NOTED,
    NO_TEST_PATHS,
    SkipNoting,
    TestRun,
    build_test_step,
    check_fails_before,
    choose_missing_test,
    find_fails_before_refusal,
    list_added_paths,
    list_new_tests,
    take_skip,
    word_fails_before_refusal,
    word_fails_before_unrun,
)
from orbit.agent.domain.proofs import ProofKind
from orbit.agent.domain.proving import ImagesRefused, ProofConfirmed, ProofRefused, SetupFailed
from orbit.agent.domain.verification import StepFailed, StepKilled, StepPassed, VerificationStep

PYTEST = ("uv", "run", "pytest", "-q")
VITEST = ("npx", "vitest", "run")
PYTHON_TESTS = TestPathEntry(paths=("tests/**/test_*.py",), command=PYTEST)
WEB_TESTS = TestPathEntry(paths=("web/**/*.test.ts",), command=VITEST)
EVERY_PYTHON_FILE = TestPathEntry(paths=("**/*.py",), command=("python", "-m", "unittest"))
REFUSED_RUNS = [
    (
        StepFailed("E   ModuleNotFoundError: No module named 'app.fixed'", 2),
        "The test failed before any test body ran: ModuleNotFoundError.",
    ),
    (
        StepFailed("1 failed", 3),
        "The test exited with status 3, not pytest's status for failing tests.",
    ),
    (StepFailed("uv: not found"), "The test couldn't start:\n\nuv: not found"),
    (StepKilled("Killed"), "The test was killed."),
]


ADDED_CASES = [
    (frozenset(), frozenset({"tests/test_a.py"}), ("tests/test_a.py",)),
    (frozenset({"tests/test_a.py"}), frozenset({"tests/test_a.py"}), ()),
    (frozenset({"tests/test_a.py"}), frozenset(), ()),
    (frozenset(), frozenset(), ()),
]


@pytest.mark.parametrize(("before", "now", "added"), ADDED_CASES)
def test_only_a_changed_path_tracked_now_and_not_before_is_added(
    before: frozenset[str], now: frozenset[str], added: tuple[str, ...]
) -> None:
    assert list_added_paths(["tests/test_a.py"], before, now) == added


def test_added_paths_keep_the_changed_order() -> None:
    changed = ["b.py", "a.py", "c.py"]
    assert list_added_paths(changed, frozenset({"c.py"}), frozenset(changed)) == ("b.py", "a.py")


def test_added_files_an_entry_matches_are_run_with_its_command() -> None:
    added = ["tests/test_bug.py", "src/app.py", "tests/unit/test_more.py"]
    assert list_new_tests(added, (PYTHON_TESTS,), "spec") == (
        TestRun(("tests/test_bug.py", "tests/unit/test_more.py"), PYTEST),
    )


def test_each_file_is_run_by_the_first_entry_it_matches() -> None:
    added = ["tests/test_bug.py", "web/src/a.test.ts", "tools/check.py"]
    assert list_new_tests(added, (WEB_TESTS, PYTHON_TESTS, EVERY_PYTHON_FILE), "spec") == (
        TestRun(("web/src/a.test.ts",), VITEST),
        TestRun(("tests/test_bug.py",), PYTEST),
        TestRun(("tools/check.py",), EVERY_PYTHON_FILE.command),
    )


def test_files_under_the_spec_folder_are_never_run() -> None:
    added = ["tests/spec/test_x.py", "orbit-spec/tests/test_y.py"]
    entry = TestPathEntry(paths=("**/test_*.py",), command=PYTEST)
    assert list_new_tests(added, (entry,), "orbit-spec") == (
        TestRun(("tests/spec/test_x.py",), PYTEST),
    )


def test_no_matching_file_runs_nothing() -> None:
    assert list_new_tests(["src/app.py"], (PYTHON_TESTS,), "spec") == ()


def test_a_runs_step_appends_its_files_to_the_command() -> None:
    run = TestRun(("tests/test_a.py", "tests/test_b.py"), PYTEST)
    assert build_test_step(run) == VerificationStep(
        "New tests before the fix: uv run pytest -q",
        (*PYTEST, "tests/test_a.py", "tests/test_b.py"),
    )


def test_a_run_failing_on_an_assertion_shows_the_bug() -> None:
    outcome = StepFailed("E   assert 2 == 3\n1 failed", 1)
    assert check_fails_before(outcome, PYTEST) == ProofConfirmed(outcome.output)


def test_a_run_that_passes_doesnt_show_the_bug() -> None:
    assert check_fails_before(StepPassed("1 passed"), PYTEST) == ProofRefused(
        "They passed:\n\n1 passed"
    )


@pytest.mark.parametrize(("outcome", "reason"), REFUSED_RUNS)
def test_a_run_that_doesnt_fail_on_an_assertion_is_refused(
    outcome: StepFailed | StepKilled, reason: str
) -> None:
    assert check_fails_before(outcome, PYTEST) == ProofRefused(reason)


def test_the_refusal_of_a_passing_run_says_the_tests_pass() -> None:
    run = TestRun(("tests/test_a.py", "tests/test_b.py"), PYTEST)
    assert word_fails_before_refusal(run, StepPassed("1 passed"), "They passed.") == (
        "Your new tests pass on the code before your change, so they don't show the bug:"
        " tests/test_a.py, tests/test_b.py. Make them fail there.\n\nThey passed."
    )


@pytest.mark.parametrize(("outcome", "reason"), REFUSED_RUNS)
def test_the_refusal_of_a_run_that_didnt_pass_doesnt_say_the_tests_pass(
    outcome: StepFailed | StepKilled, reason: str
) -> None:
    run = TestRun(("tests/test_a.py",), PYTEST)
    assert find_fails_before_refusal((run,), (outcome,)) == (
        "Your new tests don't fail on an assertion on the code before your change, so they"
        " don't show the bug: tests/test_a.py. Make them fail there on an assertion."
        f"\n\n{reason}"
    )


@pytest.mark.parametrize(
    ("kinds", "missing"),
    [({"test"}, NO_NEW_TEST), ({"test", "rule"}, NO_NEW_TEST), ({"rule"}, None)],
)
def test_only_a_test_proof_asks_for_a_new_test(kinds: set[ProofKind], missing: str | None) -> None:
    assert choose_missing_test(kinds) == missing


def test_the_first_run_not_showing_the_bug_is_sent_back() -> None:
    runs = (TestRun(("tests/test_a.py",), PYTEST), TestRun(("web/a.test.ts",), VITEST))
    outcomes = (StepFailed("1 failed", 1), StepPassed("1 passed"))
    assert find_fails_before_refusal(runs, outcomes) == word_fails_before_refusal(
        runs[1], outcomes[1], "They passed:\n\n1 passed"
    )


def test_runs_that_all_show_the_bug_send_nothing_back() -> None:
    runs = (TestRun(("tests/test_a.py",), PYTEST),)
    assert find_fails_before_refusal(runs, (StepFailed("1 failed", 1),)) is None


def test_runs_unstarted_for_want_of_an_image_are_noted_with_the_refusal() -> None:
    assert word_fails_before_unrun(ImagesRefused("No habitat.")) == (
        "Couldn't check that the fix's new tests fail before it, as they couldn't run: No habitat."
    )


def test_runs_unstarted_for_a_failed_setup_are_noted_with_its_output() -> None:
    assert word_fails_before_unrun(SetupFailed("  npm ci failed\n")) == (
        "Couldn't check that the fix's new tests fail before it, as they couldn't run:"
        " The project's setup failed:\n\nnpm ci failed"
    )


@pytest.mark.parametrize(
    ("noted", "task_id", "noting"),
    [
        (NO_SKIPS_NOTED, "t1", SkipNoting(frozenset({"t1"}), NO_TEST_PATHS)),
        (frozenset({"t1"}), "t1", SkipNoting(frozenset({"t1"}), None)),
        (frozenset({"t1"}), "t2", SkipNoting(frozenset({"t1", "t2"}), NO_TEST_PATHS)),
    ],
)
def test_a_skip_is_noticed_only_at_each_tasks_first(
    noted: frozenset[str], task_id: str, noting: SkipNoting
) -> None:
    assert take_skip(noted, task_id) == noting
