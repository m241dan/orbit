from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.domain.proofs import (
    find_spec_folder,
)
from orbit.agent.domain.proving import (
    MAX_PROOF_BYTES,
    MAX_PROOF_FILES,
    CopyFilesRefused,
    CopyOwner,
    ImagesRefused,
    ProofAttachment,
    ProofByRule,
    ProofByTest,
    ProofConfirmed,
    ProofRefused,
    RuleExamples,
    RunsUnstarted,
    SetupFailed,
    check_proof,
    check_rule_runs,
    check_test_runs,
    find_hidden_files,
    find_proof_place,
    find_rule_examples,
    find_test_runner,
    is_repository_path,
    list_attached_files,
    mark_proven,
    pick_copy_files,
    read_proof_attachment,
    read_proof_files,
    refuse_folder_command,
    refuse_folder_run,
    refuse_proof_paths,
    refuse_proof_reuse,
    refuse_rule_command,
    word_hidden_refusal,
    word_proof_confirmed,
    word_proof_note,
    word_proof_unstarted,
    word_runs_unstarted,
    word_setup_failure,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import CommitReview, Finding, ReviewGroup, ReviewJob
from orbit.agent.domain.verification import StepFailed, StepKilled, StepOutcome, StepPassed

TEST_ARGUMENTS: Mapping[str, Any] = {
    "finding": " F2 ",
    "kind": "test",
    "files": ["spec/bug-regression/test_parse.py"],
    "command": ["uv", "run", "pytest", "spec/bug-regression/test_parse.py"],
    "note": "  It's the empty line.  ",
}

RULE_FILES = ("spec/lint/ruff.toml", "spec/lint/flag.py", "spec/lint/accept.py")

RULE_ARGUMENTS: Mapping[str, Any] = {
    "finding": "F3",
    "kind": "rule",
    "files": list(RULE_FILES),
    "command": ["ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml"],
    "place": " src/app/parse.py ",
}


def test_a_test_attachment_reads_its_finding_files_command_and_note_stripped() -> None:
    assert read_proof_attachment(TEST_ARGUMENTS) == ProofByTest(
        "F2",
        ("spec/bug-regression/test_parse.py",),
        ("uv", "run", "pytest", "spec/bug-regression/test_parse.py"),
        "It's the empty line.",
    )


def test_a_rule_attachment_reads_its_place_stripped_and_no_note_as_empty() -> None:
    attachment = read_proof_attachment(RULE_ARGUMENTS)
    assert attachment == ProofByRule(
        "F3",
        RULE_FILES,
        ("ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml"),
        "src/app/parse.py",
        "",
    )


def test_an_attachment_names_each_file_once() -> None:
    files = ["spec/bug-regression/a.py", "spec/bug-regression/a.py"]
    attachment = read_proof_attachment({**TEST_ARGUMENTS, "files": files})
    assert isinstance(attachment, ProofAttachment)
    assert attachment.files == ("spec/bug-regression/a.py",)


def outside(path: str) -> str:
    return f"{path!r} isn't a relative path inside the repository."


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"finding": "  "}, "Name the finding, such as F2."),
        ({"kind": "bench"}, "Say which kind of proof it is: test or rule."),
        ({"kind": None}, "Say which kind of proof it is: test or rule."),
        ({"files": []}, "Name the new files your proof adds, as a list of their paths."),
        (
            {"files": "spec/bug-regression/a.py"},
            "Name the new files your proof adds, as a list of their paths.",
        ),
        (
            {"files": ["spec/bug-regression/a.py", 3]},
            "Name the new files your proof adds, as a list of their paths.",
        ),
        ({"files": ["../x"]}, outside("../x")),
        ({"files": ["/etc/passwd"]}, outside("/etc/passwd")),
        ({"files": ["spec//a.py"]}, outside("spec//a.py")),
        ({"files": ["spec/./a.py"]}, outside("spec/./a.py")),
        ({"files": ["spec\\a.py"]}, outside("spec\\a.py")),
        ({"files": [""]}, outside("")),
        (
            {"files": [f"spec/bug-regression/t{n}.py" for n in range(21)]},
            "A proof adds at most 20 files.",
        ),
        ({"command": []}, "Give the command that runs your proof, as a list of its arguments."),
        (
            {"command": "pytest"},
            "Give the command that runs your proof, as a list of its arguments.",
        ),
        (
            {"command": ["pytest", 1]},
            "Give the command that runs your proof, as a list of its arguments.",
        ),
        ({"place": "src/app.py"}, "A test has no place; leave it out."),
    ],
)
def test_an_attachment_is_refused_with_why(change: dict[str, Any], refusal: str) -> None:
    assert read_proof_attachment({**TEST_ARGUMENTS, **change}) == ArgumentsRefused(refusal)


@pytest.mark.parametrize(
    ("place", "refusal"),
    [
        (None, "Name the path your rule must flag, as place."),
        ("  ", "Name the path your rule must flag, as place."),
        ("../app.py", outside("../app.py")),
    ],
)
def test_a_rule_needs_a_place_inside_the_repository(place: str | None, refusal: str) -> None:
    arguments = {**RULE_ARGUMENTS, "place": place}
    assert read_proof_attachment(arguments) == ArgumentsRefused(refusal)


def test_twenty_files_are_as_many_as_a_proof_adds() -> None:
    files = [f"spec/bug-regression/t{n}.py" for n in range(MAX_PROOF_FILES)]
    assert isinstance(read_proof_attachment({**TEST_ARGUMENTS, "files": files}), ProofAttachment)


def test_a_repository_path_is_relative_with_named_parts() -> None:
    assert is_repository_path("spec/bug-regression/test_a.py")
    assert not is_repository_path("spec/")


TEST = ProofByTest("F2", ("spec/bug-regression/test_a.py",), ("pytest",))
RULE = ProofByRule("F3", RULE_FILES, ("ruff", "check", "--ignore-noqa"), "src/a.py")
TRACKED = ("src/a.py", "spec/orbit.toml")


def changed(*paths: str, text: str = "assert False\n") -> dict[str, str | None]:
    return dict.fromkeys(paths, text)


BAD_EXAMPLES_REFUSAL = (
    "A rule's files need exactly one example it must flag, named flag.<ext>, and one it must"
    " accept, named accept.<ext>."
)


@pytest.mark.parametrize(
    ("attachment", "refusal"),
    [
        (
            replace(TEST, files=("tests/test_a.py",)),
            "tests/test_a.py isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            replace(TEST, files=("node_modules",)),
            "node_modules isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            replace(TEST, files=("spec/bug-regression",)),
            "spec/bug-regression isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            replace(TEST, files=("spec/lint/test_a.py",)),
            "spec/lint/test_a.py isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            replace(RULE, files=("spec/orbit.toml",)),
            "spec/orbit.toml isn't in spec/lint/, where a rule's files go.",
        ),
        (
            replace(RULE, files=("build", *RULE_FILES)),
            "build isn't in spec/lint/, where a rule's files go.",
        ),
        (
            replace(TEST, files=("spec/bug-regression/test_old.py",)),
            "spec/bug-regression/test_old.py is already in the repository at the reviewed commit;"
            " a proof adds new files.",
        ),
        (
            replace(TEST, files=("spec/bug-regression/test_old.py", "tests/test_a.py")),
            "tests/test_a.py isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            replace(RULE, files=("spec/lint/ruff.toml", "spec/lint/flag.py")),
            BAD_EXAMPLES_REFUSAL,
        ),
        (
            replace(RULE, files=("spec/lint/flag.", "spec/lint/accept.py")),
            BAD_EXAMPLES_REFUSAL,
        ),
        (
            replace(RULE, files=(*RULE_FILES, "spec/lint/more/flag.js")),
            BAD_EXAMPLES_REFUSAL,
        ),
        (
            replace(RULE, place="src/b.py"),
            "src/b.py isn't a file of the reviewed commit; place names the project file your rule"
            " must flag.",
        ),
        (
            replace(RULE, place="spec/lint/flag.py"),
            "spec/lint/flag.py is one of your proof's own files; place names the project file your"
            " rule must flag.",
        ),
        (TEST, None),
        (RULE, None),
    ],
)
def test_paths_that_cant_be_the_proof_are_refused_with_why_before_the_copy_is_read(
    attachment: ProofAttachment, refusal: str | None
) -> None:
    tracked = (*TRACKED, "spec/bug-regression/test_old.py")
    assert refuse_proof_paths(attachment, "spec", tracked) == refusal


def test_a_test_goes_in_orbit_spec_when_the_project_has_its_own_spec_folder() -> None:
    tracked = ("spec/foo_spec.rb",)
    spec = find_spec_folder(tracked)
    assert refuse_proof_paths(TEST, spec, tracked) == (
        "spec/bug-regression/test_a.py isn't in orbit-spec/bug-regression/, where a test's files"
        " go."
    )
    moved = replace(TEST, files=("orbit-spec/bug-regression/test_a.py",))
    assert refuse_proof_paths(moved, spec, tracked) is None


@pytest.mark.parametrize(
    ("copy", "refusal"),
    [
        (changed(*TEST.files, "src/a.py"), None),
        (
            changed("spec/bug-regression/test_b.py"),
            "spec/bug-regression/test_a.py isn't among your copy's new files.",
        ),
        (
            {"spec/bug-regression/test_a.py": None},
            "spec/bug-regression/test_a.py isn't among your copy's new files.",
        ),
    ],
)
def test_files_missing_from_the_copy_are_refused(
    copy: dict[str, str | None], refusal: str | None
) -> None:
    assert check_proof(TEST, copy) == refusal


def test_files_over_256_kb_in_all_are_refused() -> None:
    files = tuple(f"spec/bug-regression/t{n}.py" for n in range(3))
    attachment = replace(TEST, files=files)
    copy = changed(*files, text="x" * 100_000)
    assert check_proof(attachment, copy) == (
        "Your proof's files hold 300 KB, over the 262 KB a proof may hold."
    )


@pytest.mark.parametrize("owner", ["proof", "scenario"])
def test_copy_files_filling_the_budget_are_picked(owner: CopyOwner) -> None:
    copy = {"a.py": "x" * MAX_PROOF_BYTES, "b.py": "unpicked"}
    assert pick_copy_files(["a.py"], copy, owner) == {"a.py": "x" * MAX_PROOF_BYTES}


@pytest.mark.parametrize(
    ("owner", "refusal"),
    [
        ("proof", "Your proof's files hold 262 KB, over the 262 KB a proof may hold."),
        ("scenario", "Your scenario's files hold 262 KB, over the 262 KB a scenario may hold."),
    ],
)
def test_copy_files_one_byte_over_the_budget_are_refused_for_their_owner(
    owner: CopyOwner, refusal: str
) -> None:
    copy = {"a.py": "x" * MAX_PROOF_BYTES, "b.py": "x"}
    assert pick_copy_files(["a.py", "b.py"], copy, owner) == CopyFilesRefused(refusal)


@pytest.mark.parametrize("copy", [{}, {"a.py": None}])
def test_a_file_the_copy_didnt_add_is_refused(
    copy: dict[str, str | None],
) -> None:
    assert pick_copy_files(["a.py"], copy, "scenario") == CopyFilesRefused(
        "a.py isn't among your copy's new files."
    )


RUFF_UNSUPPRESSED = (
    "Your rule's command runs Ruff, so it must ignore suppression comments: add --ignore-noqa."
)
ESLINT_UNSUPPRESSED = (
    "Your rule's command runs ESLint, so it must ignore suppression comments: add"
    " --no-inline-config."
)


@pytest.mark.parametrize(
    ("attachment", "copy", "refusal"),
    [
        (replace(TEST, command=("ruff", "check")), changed(*TEST.files), None),
        (RULE, changed(*RULE.files), None),
        (replace(RULE, command=("ruff", "check")), changed(*RULE.files), RUFF_UNSUPPRESSED),
        (
            replace(RULE, command=("ruff", "check")),
            changed(*RULE.files[:2]),
            "spec/lint/accept.py isn't among your copy's new files.",
        ),
    ],
)
def test_a_proof_is_checked_by_its_copys_files_first_then_by_its_kinds_command(
    attachment: ProofAttachment, copy: dict[str, str | None], refusal: str | None
) -> None:
    assert check_proof(attachment, copy) == refusal


def test_a_rule_has_its_place_and_a_test_none() -> None:
    assert find_proof_place(RULE) == "src/a.py"
    assert find_proof_place(TEST) is None


def test_a_rules_examples_are_its_flag_and_accept_files() -> None:
    assert find_rule_examples(RULE_FILES) == RuleExamples(
        "spec/lint/flag.py", "spec/lint/accept.py"
    )


def test_a_proofs_files_are_read_from_the_copys_changes() -> None:
    copy = {**changed(*TEST.files), "src/a.py": "changed\n"}
    assert read_proof_files(TEST.files, copy) == {"spec/bug-regression/test_a.py": "assert False\n"}


@pytest.mark.parametrize(
    ("command", "refusal"),
    [
        (
            ("ruff", "check", "spec/lint"),
            RUFF_UNSUPPRESSED,
        ),
        (
            ("uv", "run", "ruff", "check"),
            RUFF_UNSUPPRESSED,
        ),
        (
            ("npx", "eslint", "src"),
            ESLINT_UNSUPPRESSED,
        ),
        (
            ("node_modules/.bin/eslint", "src"),
            ESLINT_UNSUPPRESSED,
        ),
    ],
)
def test_a_rule_command_must_ignore_suppression_comments(
    command: tuple[str, ...], refusal: str
) -> None:
    assert refuse_rule_command(command) == refusal


@pytest.mark.parametrize(
    "command",
    [
        ("ruff", "check", "--ignore-noqa"),
        ("npx", "eslint", "--no-inline-config", "src"),
        ("semgrep", "--config", "spec/lint/rule.yml"),
    ],
)
def test_a_rule_command_ignoring_suppression_comments_or_of_another_linter_passes(
    command: tuple[str, ...],
) -> None:
    assert refuse_rule_command(command) is None


@pytest.mark.parametrize(
    ("command", "runner"),
    [
        (("uv", "run", "pytest", "spec"), "pytest"),
        (("python", "-m", "pytest"), "pytest"),
        (("npx", "vitest", "run"), "vitest"),
        (("npm", "test"), "npm"),
        (("go", "test", "./..."), "go"),
        (("cargo", "test"), "cargo"),
        (("./run-tests.sh",), None),
    ],
)
def test_a_test_runner_is_found_among_the_commands_words(
    command: tuple[str, ...], runner: str | None
) -> None:
    assert find_test_runner(command) == runner


PYTEST = ("uv", "run", "pytest", "spec/bug-regression/test_a.py")
ASSERTED = StepFailed("E   assert 2 == 3\n1 failed", 1)
COMMIT = "1a2b3c4d5e6f7a8b"


def test_a_test_failing_on_an_assertion_three_times_is_confirmed_with_its_output() -> None:
    verdict = check_test_runs(PYTEST, (ASSERTED, ASSERTED, ASSERTED), COMMIT)
    assert verdict == ProofConfirmed(ASSERTED.output)


def test_cargo_test_failing_with_101_is_confirmed() -> None:
    failed = StepFailed("test result: FAILED. 0 passed; 1 failed", 101)
    assert isinstance(check_test_runs(("cargo", "test"), (failed,) * 3, COMMIT), ProofConfirmed)


def test_a_program_not_in_the_table_failing_with_any_status_is_confirmed() -> None:
    failed = StepFailed("expected 3, got 2", 3)
    assert isinstance(check_test_runs(("./check.sh",), (failed,) * 3, COMMIT), ProofConfirmed)


def refusal(outcomes: tuple[StepOutcome, ...], command: tuple[str, ...] = PYTEST) -> str:
    verdict = check_test_runs(command, outcomes, COMMIT)
    assert isinstance(verdict, ProofRefused)
    return verdict.reason


def test_a_test_that_passes_doesnt_show_the_bug() -> None:
    passed = StepPassed("1 passed")
    assert refusal((passed,) * 3) == "The test passed at 1a2b3c4, so it doesn't show the bug."


def test_a_test_that_fails_twice_and_passes_once_is_flaky() -> None:
    outcomes = (ASSERTED, StepPassed("1 passed"), ASSERTED)
    assert refusal(outcomes) == "The test passed on run 2 of 3: it's flaky."


def test_a_test_that_failed_before_any_test_body_ran_is_refused_naming_the_marker() -> None:
    failed = StepFailed("collecting ...\nERROR COLLECTING: no\n", 1)
    assert refusal((failed,) * 3) == "The test failed before any test body ran: error collecting."


def collection_failure(*paths: str) -> StepFailed:
    headers = "".join(f"___ ERROR collecting {path} ___\nE   ImportError: no\n" for path in paths)
    summary = "".join(f"ERROR collecting {path}\n" for path in paths)
    return StepFailed(f"collecting ...\n{headers}\n{summary}Interrupted: errors", 1)


def test_a_test_failing_to_collect_one_file_is_refused_naming_that_file() -> None:
    failed = collection_failure("spec/x/test_a.py")
    assert refusal((failed,) * 3) == (
        "The test failed before any test body ran: error collecting spec/x/test_a.py."
    )


def test_a_test_failing_to_collect_two_files_is_refused_naming_both_in_order() -> None:
    failed = collection_failure("spec/x/test_b.py", "spec/x/test_a.py")
    assert refusal((failed,) * 3) == (
        "The test failed before any test body ran: error collecting spec/x/test_b.py,"
        " spec/x/test_a.py."
    )


def test_a_test_failing_to_collect_seven_files_is_refused_naming_five_and_the_rest_counted() -> (
    None
):
    failed = collection_failure(*(f"spec/x/test_{n}.py" for n in range(7)))
    named = ", ".join(f"spec/x/test_{n}.py" for n in range(5))
    assert refusal((failed,) * 3) == (
        f"The test failed before any test body ran: error collecting {named} and 2 more."
    )


def test_an_overlong_file_failing_to_collect_is_named_cut() -> None:
    reason = refusal((collection_failure(f"spec/{'a' * 500}.py"),) * 3)
    assert reason == (
        f"The test failed before any test body ran: error collecting spec/{'a' * 194}…."
    )


def test_an_import_error_without_a_collection_error_is_refused_naming_the_marker() -> None:
    failed = StepFailed("E   ImportError: cannot import name 'parse'\nspec/x/test_a.py:1", 1)
    assert refusal((failed,) * 3) == "The test failed before any test body ran: ImportError."


def test_a_test_failing_with_module_not_found_is_refused() -> None:
    failed = StepFailed("E   ModuleNotFoundError: No module named 'app'", 1)
    assert refusal((ASSERTED, failed, ASSERTED)) == (
        "The test failed before any test body ran: ModuleNotFoundError."
    )


def test_pytest_exiting_2_is_refused_as_not_its_status_for_failing_tests() -> None:
    failed = StepFailed("Interrupted: 1 error", 2)
    assert refusal((failed,) * 3) == (
        "The test exited with status 2, not pytest's status for failing tests."
    )


def test_cargo_exiting_1_is_refused_as_not_its_status_for_failing_tests() -> None:
    failed = StepFailed("error: no such command", 1)
    assert refusal((failed,) * 3, ("cargo", "test")) == (
        "The test exited with status 1, not cargo's status for failing tests."
    )


def test_a_killed_test_is_refused() -> None:
    assert refusal((ASSERTED, StepKilled("Killed"), ASSERTED)) == "The test was killed."


def test_a_test_that_couldnt_start_is_refused_with_its_output() -> None:
    unstarted = StepFailed("No such file: pytest", None, "pytest")
    assert refusal((unstarted,) * 3) == "The test couldn't start:\n\nNo such file: pytest"


@pytest.mark.parametrize(
    ("outcome", "reason"),
    [
        (StepPassed("1 passed"), "The test passed at 1a2b3c4, so it doesn't show the bug."),
        (ASSERTED, None),
    ],
    ids=["passed", "asserted"],
)
def test_one_run_of_a_test_is_judged_by_how_it_ended(
    outcome: StepOutcome, reason: str | None
) -> None:
    verdict = check_test_runs(PYTEST, (outcome,), COMMIT)
    assert (verdict.reason if isinstance(verdict, ProofRefused) else None) == reason


ROOT = "/work/proof-T1"
FLAGGED = StepFailed("src/a.py:3:1: B006 Do not use mutable defaults\nFound 1 error.", 1)
FLAG = StepFailed("spec/lint/flag.py:1:1: B006", 1)
ACCEPT = StepPassed("All checks passed!")


def test_a_rule_flagging_the_place_and_its_flag_example_not_its_accept_one_is_confirmed() -> None:
    assert check_rule_runs("src/a.py", ROOT, FLAGGED, FLAG, ACCEPT) == ProofConfirmed(
        FLAGGED.output
    )


@pytest.mark.parametrize(
    "output",
    [
        "src/api.py:3:1: X100",
        "Found an error\nsrc/api.py:3:1: X100",
        "error in  src/api.py",
        "'src/api.py': X100",
        "x:src/api.py",
        "./src/api.py:3:1: X100",
        "/work/proof-T1/src/api.py\n  3:1  error  X  no-x",
        "/work/proof-T1/src/api.py:3:1: X100",
    ],
)
def test_a_rule_naming_the_place_as_a_whole_path_is_confirmed(output: str) -> None:
    project = StepFailed(output, 1)
    assert check_rule_runs("src/api.py", ROOT, project, FLAG, ACCEPT) == ProofConfirmed(output)


@pytest.mark.parametrize(
    "output",
    [
        "tests/test_api.py:3:1: X100",
        "src/webapp/api.pyi:1:1: X100",
        "src/webapp/api.py:1:1: X100",
        "api.py.bak:1:1: X100",
        "./tests/test_api.py:3:1: X100",
        "/work/proof-T1/tests/test_api.py:3:1: X100",
    ],
)
def test_a_rule_naming_the_place_only_inside_another_path_is_refused(output: str) -> None:
    assert check_rule_runs("api.py", ROOT, StepFailed(output, 1), FLAG, ACCEPT) == ProofRefused(
        "The rule failed over the project without naming api.py."
    )


@pytest.mark.parametrize(
    "output",
    [
        "src/webapp/api.py:1:1: X100",
        "src/api.pyi:1:1: X100",
        "/other/src/api.py:3:1: X100",
        "/work/proof-T2/src/api.py:3:1: X100",
        "/elsewhere/work/proof-T1/src/api.py:3:1: X100",
        "x/./src/api.py:3:1: X100",
        "../src/api.py:3:1: X100",
    ],
)
def test_a_rule_naming_the_place_under_another_root_or_path_is_refused(output: str) -> None:
    assert check_rule_runs("src/api.py", ROOT, StepFailed(output, 1), FLAG, ACCEPT) == ProofRefused(
        "The rule failed over the project without naming src/api.py."
    )


@pytest.mark.parametrize(
    ("runs", "reason"),
    [
        (
            (ACCEPT, FLAG, ACCEPT),
            "The rule passed over the project, so it doesn't flag src/a.py.",
        ),
        (
            (StepKilled("Killed"), FLAG, ACCEPT),
            "The rule was killed over the project.",
        ),
        (
            (StepFailed("No such file: ruff src/a.py"), FLAG, ACCEPT),
            "The rule couldn't run over the project:\n\nNo such file: ruff src/a.py",
        ),
        (
            (FLAGGED, ACCEPT, ACCEPT),
            "The rule passed its flag example, which it must flag.",
        ),
        (
            (FLAGGED, StepKilled("Killed"), ACCEPT),
            "The rule was killed on its flag example.",
        ),
        (
            (FLAGGED, StepFailed("No such file: ruff"), ACCEPT),
            "The rule couldn't run on its flag example:\n\nNo such file: ruff",
        ),
        (
            (FLAGGED, FLAG, StepKilled("Killed")),
            "The rule was killed on its accept example.",
        ),
        (
            (FLAGGED, FLAG, StepFailed("spec/lint/accept.py:1:1: B006", 1)),
            "The rule flagged its accept example, which it must pass.",
        ),
        (
            (FLAGGED, FLAG, StepFailed("No such file: ruff")),
            "The rule couldn't run on its accept example:\n\nNo such file: ruff",
        ),
    ],
)
def test_a_rule_that_misjudges_a_run_is_refused_saying_which(
    runs: tuple[StepOutcome, StepOutcome, StepOutcome], reason: str
) -> None:
    assert check_rule_runs("src/a.py", ROOT, *runs) == ProofRefused(reason)


def test_a_failed_setup_is_worded_with_its_output() -> None:
    assert word_setup_failure("  npm ci failed\n") == (
        "The project's setup failed, so your proof couldn't run:\n\nnpm ci failed"
    )


@pytest.mark.parametrize(
    ("unstarted", "reason"),
    [
        (ImagesRefused("No habitat."), "No habitat."),
        (
            SetupFailed("npm ci failed"),
            "The project's setup failed, so your proof couldn't run:\n\nnpm ci failed",
        ),
    ],
)
def test_a_proof_that_couldnt_start_is_refused_saying_why(
    unstarted: RunsUnstarted, reason: str
) -> None:
    assert word_proof_unstarted(unstarted) == reason


@pytest.mark.parametrize(
    ("unstarted", "consequence", "reason"),
    [
        (ImagesRefused("No habitat."), ", so it couldn't run", "No habitat."),
        (
            SetupFailed("  npm ci failed\n"),
            ", so it couldn't run",
            "The project's setup failed, so it couldn't run:\n\nnpm ci failed",
        ),
    ],
)
def test_runs_that_couldnt_start_are_worded_with_the_callers_consequence(
    unstarted: RunsUnstarted, consequence: str, reason: str
) -> None:
    assert word_runs_unstarted(unstarted, consequence) == reason


def test_runs_that_couldnt_start_are_worded_neutrally_by_default() -> None:
    assert word_runs_unstarted(SetupFailed("npm ci failed")) == (
        "The project's setup failed:\n\nnpm ci failed"
    )


def test_a_tests_note_names_its_command_the_failing_output_and_the_provers_note() -> None:
    attachment = replace(TEST, command=("pytest", "spec/bug-regression/test a.py"), note="Empty.")
    assert word_proof_note(attachment, "E   assert 2 == 3\n") == (
        "Proved by a test: pytest 'spec/bug-regression/test a.py'.\n\n"
        "E   assert 2 == 3\n\n"
        "The prover's note: Empty."
    )


def test_a_rules_note_names_the_place_and_leaves_out_an_empty_note() -> None:
    assert word_proof_note(RULE, FLAGGED.output) == (
        f"Proved by a lint rule flagging src/a.py: ruff check --ignore-noqa.\n\n{FLAGGED.output}"
    )


def test_a_confirmed_proof_is_worded_with_its_finding() -> None:
    assert word_proof_confirmed("F2") == "Orbit confirmed your proof: F2 is proven."


JOB = ReviewJob(commits=("1a2b3c4d5e",), round=0, kind=CommitReview(reviewed=("1",)))


def pending(number: int, prover: str) -> Finding:
    return Finding(
        id=f"F{number}",
        role="bugs-reviewer",
        title="Bug",
        body="Why.",
        severity="normal",
        proof="pending",
        prover=prover,
    )


def test_marking_a_finding_proven_keeps_the_note_and_leaves_the_others() -> None:
    group = ReviewGroup(
        JOB, stage="proving", provers=("7", "8"), findings=(pending(1, "7"), pending(2, "8"))
    )
    proven = mark_proven(group, "7", "F1", "test", "Proved by a test: pytest.")
    assert [(f.id, f.proof, f.proof_note, f.proof_kind) for f in proven.findings] == [
        ("F1", "proven", "Proved by a test: pytest.", "test"),
        ("F2", "pending", None, None),
    ]


def test_a_finding_no_longer_waiting_for_the_prover_isnt_marked_proven() -> None:
    group = ReviewGroup(JOB, stage="proving", provers=("7",), findings=(pending(1, "8"),))
    assert mark_proven(group, "7", "F1", "rule", "Proved.") == group


FOLDER_PYTEST = ("uv", "run", "pytest", "spec/bug-regression")


@pytest.mark.parametrize(
    ("given", "read"),
    [(None, None), (list(FOLDER_PYTEST), FOLDER_PYTEST)],
)
def test_an_attachments_folder_command_is_read_when_given(
    given: list[str] | None, read: tuple[str, ...] | None
) -> None:
    attachment = read_proof_attachment({**TEST_ARGUMENTS, "folder_command": given})
    assert isinstance(attachment, ProofByTest)
    assert attachment.folder_command == read


@pytest.mark.parametrize("given", [[], "pytest", ["pytest", 1]])
def test_a_folder_command_that_isnt_a_list_of_strings_is_refused(given: object) -> None:
    assert read_proof_attachment({**RULE_ARGUMENTS, "folder_command": given}) == (
        ArgumentsRefused(
            "Give folder_command as a non-empty list of its arguments, or leave it out."
        )
    )


def test_a_rules_folder_command_must_ignore_suppression_comments_too() -> None:
    attachment = replace(RULE, folder_command=("ruff", "check", "spec/lint"))
    assert check_proof(attachment, changed(*RULE.files)) == RUFF_UNSUPPRESSED


ASKED = (
    "No command runs spec/bug-regression/ yet, so give folder_command: the command that runs"
    " every proof in it, which Orbit runs once after your proof's own runs and which must fail as"
    " your proof does."
)
KNOWN = (
    "The spec folder already runs bug-regression with uv run pytest spec/bug-regression; leave"
    " folder_command out."
)


@pytest.mark.parametrize(
    ("folder_command", "known", "refusal"),
    [
        (None, {}, ASKED),
        (None, {"lint": ("ruff",)}, ASKED),
        (FOLDER_PYTEST, {"bug-regression": FOLDER_PYTEST}, KNOWN),
        (FOLDER_PYTEST, {}, None),
        (None, {"bug-regression": FOLDER_PYTEST}, None),
    ],
)
def test_a_folder_command_is_required_only_while_none_runs_the_kinds_subfolder(
    folder_command: tuple[str, ...] | None,
    known: dict[str, tuple[str, ...]],
    refusal: str | None,
) -> None:
    attachment = replace(TEST, folder_command=folder_command)
    assert refuse_folder_command(attachment, "spec", known) == refusal


def test_a_rule_without_a_folder_command_names_the_lint_subfolder() -> None:
    refusal = refuse_folder_command(RULE, "orbit-spec", {})
    assert refusal is not None
    assert refusal.startswith("No command runs orbit-spec/lint/ yet")


def test_a_path_another_kept_proof_uses_is_refused() -> None:
    path = TEST.files[0]
    refusal = refuse_proof_reuse(TEST.files, ("spec/bug-regression/other.py", path))
    assert refusal == f"{path} is another proof's; pick another name."


def test_paths_no_kept_proof_uses_are_free() -> None:
    assert refuse_proof_reuse(TEST.files, ("spec/bug-regression/other.py",)) is None


FOLDER_TEST = replace(TEST, folder_command=FOLDER_PYTEST)
FOLDER_RULE = replace(RULE, folder_command=("ruff", "check", "--ignore-noqa", "spec/lint"))
UNMATCHED = "Your folder_command doesn't fail as your proof does: "


@pytest.mark.parametrize(
    ("attachment", "outcome", "refusal"),
    [
        (FOLDER_TEST, ASSERTED, None),
        (
            FOLDER_TEST,
            StepPassed("1 passed"),
            f"{UNMATCHED}The test passed at c0ffee1, so it doesn't show the bug.",
        ),
        (
            FOLDER_TEST,
            StepFailed("collected 0 items", 5),
            f"{UNMATCHED}The test failed before any test body ran: collected 0 items.",
        ),
        (FOLDER_RULE, StepFailed("src/a.py:1:1 B006", 1), None),
        (
            FOLDER_RULE,
            StepFailed("src/b.py:1:1 B006", 1),
            f"{UNMATCHED}The rule failed over the project without naming src/a.py.",
        ),
    ],
)
def test_a_folder_commands_run_must_fail_as_its_proof_does(
    attachment: ProofAttachment, outcome: StepOutcome, refusal: str | None
) -> None:
    assert refuse_folder_run(attachment, ROOT, outcome, "c0ffee1234") == refusal


VARIANT = "spec/bug-regression/test_a_edge.py"
HIDDEN_TEST = replace(TEST, hidden=(VARIANT,))


def test_a_test_attachment_reads_its_hidden_variant_once_each() -> None:
    attachment = read_proof_attachment({**TEST_ARGUMENTS, "hidden": [VARIANT, VARIANT]})
    assert isinstance(attachment, ProofByTest)
    assert attachment.hidden == (VARIANT,)


def test_an_attachment_without_hidden_has_no_variant() -> None:
    attachment = read_proof_attachment(TEST_ARGUMENTS)
    assert isinstance(attachment, ProofAttachment)
    assert find_hidden_files(attachment) == ()


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        (
            {**RULE_ARGUMENTS, "hidden": [VARIANT]},
            "A rule has no hidden variant; leave hidden out.",
        ),
        ({**RULE_ARGUMENTS, "hidden": []}, "A rule has no hidden variant; leave hidden out."),
        (
            {**TEST_ARGUMENTS, "hidden": []},
            "Give hidden as a non-empty list of the variant's file paths, or leave it out.",
        ),
        (
            {**TEST_ARGUMENTS, "hidden": "spec/bug-regression/b.py"},
            "Give hidden as a non-empty list of the variant's file paths, or leave it out.",
        ),
        ({**TEST_ARGUMENTS, "hidden": ["../b.py"]}, outside("../b.py")),
        (
            {
                **TEST_ARGUMENTS,
                "files": [f"spec/bug-regression/t{n}.py" for n in range(19)],
                "hidden": ["spec/bug-regression/v1.py", "spec/bug-regression/v2.py"],
            },
            "A proof adds at most 20 files.",
        ),
    ],
)
def test_a_hidden_variant_is_refused_with_why(arguments: dict[str, Any], refusal: str) -> None:
    assert read_proof_attachment(arguments) == ArgumentsRefused(refusal)


@pytest.mark.parametrize(
    ("hidden", "refusal"),
    [
        ((VARIANT,), None),
        (
            ("tests/test_edge.py",),
            "tests/test_edge.py isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            ("spec/bug-regression/test_old.py",),
            "spec/bug-regression/test_old.py is already in the repository at the reviewed commit;"
            " a proof adds new files.",
        ),
        (
            TEST.files,
            "spec/bug-regression/test_a.py is one of your proof's own files; a hidden variant's"
            " files are its own.",
        ),
    ],
)
def test_a_hidden_variants_paths_are_new_files_of_the_bug_regression_folder(
    hidden: tuple[str, ...], refusal: str | None
) -> None:
    tracked = (*TRACKED, "spec/bug-regression/test_old.py")
    assert refuse_proof_paths(replace(TEST, hidden=hidden), "spec", tracked) == refusal


def test_a_hidden_variants_files_must_be_in_the_copy() -> None:
    assert check_proof(HIDDEN_TEST, changed(*TEST.files)) == (
        f"{VARIANT} isn't among your copy's new files."
    )
    assert check_proof(HIDDEN_TEST, changed(*TEST.files, VARIANT)) is None


def test_a_hidden_variants_files_count_in_the_proofs_size() -> None:
    copy = {**changed(*TEST.files, text="x" * 200_000), VARIANT: "x" * 100_000}
    assert check_proof(HIDDEN_TEST, copy) == (
        "Your proof's files hold 300 KB, over the 262 KB a proof may hold."
    )


def test_every_attached_file_is_the_proofs_then_its_variants() -> None:
    assert list_attached_files(HIDDEN_TEST) == (*TEST.files, VARIANT)
    assert list_attached_files(RULE) == RULE.files


def test_a_hidden_variants_refusal_says_its_the_variants() -> None:
    assert word_hidden_refusal("The test passed at c0ffee1, so it doesn't show the bug.") == (
        "Your hidden variant doesn't fail as your proof must: The test passed at c0ffee1, so it"
        " doesn't show the bug."
    )


def test_a_proof_note_names_nothing_of_its_hidden_variant() -> None:
    note = word_proof_note(replace(HIDDEN_TEST, note="edge"), "1 failed")
    assert VARIANT not in note
    assert "test_a_edge" not in note
