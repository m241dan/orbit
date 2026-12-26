from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.domain.proofs import find_spec_folder
from orbit.agent.domain.proving import (
    MAX_PROOF_BYTES,
    MAX_PROOF_FILES,
    NOTHING_RAN_MARKERS,
    ProofAttachment,
    ProofByRule,
    ProofByTest,
    ProofConfirmed,
    ProofRefused,
    check_proof,
    check_proof_files,
    check_rule_command,
    check_rule_runs,
    check_test_runs,
    find_proof_place,
    find_rule_examples,
    find_test_runner,
    is_repository_path,
    mark_proven,
    read_proof_attachment,
    read_proof_files,
    word_proof_confirmed,
    word_proof_note,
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


def test_new_files_in_the_kinds_folder_among_the_copys_changes_are_a_proof() -> None:
    assert check_proof_files(TEST, "spec", TRACKED, changed(*TEST.files, "src/a.py")) is None
    assert check_proof_files(RULE, "spec", TRACKED, changed(*RULE.files)) is None


@pytest.mark.parametrize(
    ("attachment", "copy", "refusal"),
    [
        (
            replace(TEST, files=("tests/test_a.py",)),
            changed("tests/test_a.py"),
            "tests/test_a.py isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            replace(TEST, files=("spec/lint/test_a.py",)),
            changed("spec/lint/test_a.py"),
            "spec/lint/test_a.py isn't in spec/bug-regression/, where a test's files go.",
        ),
        (
            replace(RULE, files=("spec/orbit.toml",)),
            changed("spec/orbit.toml"),
            "spec/orbit.toml isn't in spec/lint/, where a rule's files go.",
        ),
        (
            replace(TEST, files=("spec/bug-regression/test_old.py",)),
            changed("spec/bug-regression/test_old.py"),
            "spec/bug-regression/test_old.py is already in the repository at the reviewed commit;"
            " a proof adds new files.",
        ),
        (
            TEST,
            changed("spec/bug-regression/test_b.py"),
            "spec/bug-regression/test_a.py isn't among your copy's new files.",
        ),
        (
            TEST,
            {"spec/bug-regression/test_a.py": None},
            "spec/bug-regression/test_a.py isn't among your copy's new files.",
        ),
        (
            replace(RULE, files=("spec/lint/ruff.toml", "spec/lint/flag.py")),
            changed("spec/lint/ruff.toml", "spec/lint/flag.py"),
            "A rule's files need exactly one example it must flag, named flag.<ext>, and one it"
            " must accept, named accept.<ext>.",
        ),
        (
            replace(RULE, files=("spec/lint/flag.", "spec/lint/accept.py")),
            changed("spec/lint/flag.", "spec/lint/accept.py"),
            "A rule's files need exactly one example it must flag, named flag.<ext>, and one it"
            " must accept, named accept.<ext>.",
        ),
        (
            replace(RULE, files=(*RULE_FILES, "spec/lint/more/flag.js")),
            changed(*RULE_FILES, "spec/lint/more/flag.js"),
            "A rule's files need exactly one example it must flag, named flag.<ext>, and one it"
            " must accept, named accept.<ext>.",
        ),
    ],
)
def test_files_that_cant_be_the_proof_are_refused_with_why(
    attachment: ProofAttachment, copy: dict[str, str | None], refusal: str
) -> None:
    tracked = (*TRACKED, "spec/bug-regression/test_old.py")
    assert check_proof_files(attachment, "spec", tracked, copy) == refusal


def test_files_over_256_kb_in_all_are_refused() -> None:
    files = tuple(f"spec/bug-regression/t{n}.py" for n in range(3))
    attachment = replace(TEST, files=files)
    copy = changed(*files, text="x" * 100_000)
    assert check_proof_files(attachment, "spec", TRACKED, copy) == (
        "Your proof's files hold 300 KB, over the 262 KB a proof may hold."
    )


def test_files_of_exactly_256_kb_are_a_proof() -> None:
    copy = changed(*TEST.files, text="x" * MAX_PROOF_BYTES)
    assert check_proof_files(TEST, "spec", TRACKED, copy) is None


def test_a_test_goes_in_orbit_spec_when_the_project_has_its_own_spec_folder() -> None:
    tracked = ("spec/foo_spec.rb",)
    spec = find_spec_folder(tracked)
    in_spec = check_proof_files(TEST, spec, tracked, changed(*TEST.files))
    assert in_spec == (
        "spec/bug-regression/test_a.py isn't in orbit-spec/bug-regression/, where a test's files"
        " go."
    )
    moved = replace(TEST, files=("orbit-spec/bug-regression/test_a.py",))
    assert check_proof_files(moved, spec, tracked, changed(*moved.files)) is None


def test_a_rules_place_must_be_a_file_tracked_at_the_reviewed_commit() -> None:
    untracked = replace(RULE, place="src/b.py")
    assert check_proof_files(untracked, "spec", TRACKED, changed(*RULE.files)) == (
        "src/b.py isn't a file of the reviewed commit; place names the project file your rule"
        " must flag."
    )


def test_a_rules_place_cant_be_one_of_its_own_files() -> None:
    on_flag = replace(RULE, place="spec/lint/flag.py")
    assert check_proof_files(on_flag, "spec", TRACKED, changed(*RULE.files)) == (
        "spec/lint/flag.py is one of your proof's own files; place names the project file your"
        " rule must flag."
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
        (TEST, changed(*TEST.files), None),
        (replace(TEST, command=("ruff", "check")), changed(*TEST.files), None),
        (RULE, changed(*RULE.files), None),
        (replace(RULE, command=("ruff", "check")), changed(*RULE.files), RUFF_UNSUPPRESSED),
        (
            replace(RULE, command=("ruff", "check")),
            changed(*RULE.files[:2]),
            "spec/lint/accept.py isn't among your copy's new files.",
        ),
        (
            replace(TEST, files=("tests/test_a.py",)),
            changed("tests/test_a.py"),
            "tests/test_a.py isn't in spec/bug-regression/, where a test's files go.",
        ),
    ],
)
def test_a_proof_is_checked_by_its_files_first_then_by_its_kinds_command(
    attachment: ProofAttachment, copy: dict[str, str | None], refusal: str | None
) -> None:
    assert check_proof(attachment, "spec", TRACKED, copy) == refusal


def test_a_rule_has_its_place_and_a_test_none() -> None:
    assert find_proof_place(RULE) == "src/a.py"
    assert find_proof_place(TEST) is None


def test_a_rules_examples_are_its_flag_and_accept_files() -> None:
    assert find_rule_examples(RULE_FILES) == ("spec/lint/flag.py", "spec/lint/accept.py")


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
    assert check_rule_command(command) == refusal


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
    assert check_rule_command(command) is None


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


@pytest.mark.parametrize("marker", NOTHING_RAN_MARKERS)
def test_a_test_that_failed_before_any_test_body_ran_is_refused_naming_the_marker(
    marker: str,
) -> None:
    failed = StepFailed(f"collecting ...\n{marker.upper()}: no\n", 1)
    assert refusal((failed,) * 3) == f"The test failed before any test body ran: {marker}."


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
            (StepFailed("src/b.py:1:1: B006", 1), FLAG, ACCEPT),
            "The rule failed over the project without naming src/a.py.",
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
    proven = mark_proven(group, "7", "F1", "Proved by a test: pytest.")
    assert [(f.id, f.proof, f.proof_note) for f in proven.findings] == [
        ("F1", "proven", "Proved by a test: pytest."),
        ("F2", "pending", None),
    ]


def test_a_finding_no_longer_waiting_for_the_prover_isnt_marked_proven() -> None:
    group = ReviewGroup(JOB, stage="proving", provers=("7",), findings=(pending(1, "8"),))
    assert mark_proven(group, "7", "F1", "Proved.") == group
