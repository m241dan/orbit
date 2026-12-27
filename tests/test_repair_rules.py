from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.domain.appeals import SpecBase
from orbit.agent.domain.proofs import (
    Proof,
    ProofKind,
    ProofRecordState,
    ProofsUnread,
    StoredProof,
)
from orbit.agent.domain.proving import (
    ProofConfirmed,
    ProofRefused,
    check_rule_examples,
    check_test_ran,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.repairs import (
    NO_APPEAL,
    NO_REFERRAL_REASON,
    NO_REPAIR_FILES,
    NO_REPAIR_NOTE,
    TOO_MANY_REPAIR_FILES,
    Referral,
    RepairCopy,
    RepairRequest,
    RepairSubject,
    check_repair_texts,
    choose_repair_subject,
    read_referral,
    read_repair_request,
    refuse_repair_files,
    word_no_command,
    word_no_examples,
    word_no_rule_command,
    word_repair_proofs_unread,
)
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
)

TEST = "spec/bug-regression/test_parse.py"
FLAG = "spec/lint/flag.py"
ACCEPT = "spec/lint/accept.py"
RULE = "spec/lint/rule.py"
PYTEST = ("uv", "run", "pytest", TEST)


def stored(
    files: dict[str, str], kind: ProofKind = "test", state: ProofRecordState = "confirmed"
) -> StoredProof:
    return StoredProof(
        1,
        Proof(
            session_id="s",
            batch="batch-1",
            finding="F1",
            commit="c1",
            kind=kind,
            files=files,
            command=PYTEST if kind == "test" else ("ruff", "check", "--ignore-noqa"),
            place=None if kind == "test" else "src/app.py",
            note="",
            output="",
            at=datetime(2026, 3, 14, tzinfo=UTC),
            state=state,
        ),
    )


def repairing(**changed: Any) -> dict[str, Any]:
    return {"appeal": "A1", "files": [TEST], "note": "Imported parse."} | changed


def test_a_repair_reads_as_its_appeal_files_once_each_and_note() -> None:
    arguments = repairing(files=[TEST, TEST], note=" Imported parse. ")
    assert read_repair_request(arguments) == RepairRequest("A1", (TEST,), "Imported parse.")


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        (repairing(appeal=" "), NO_APPEAL),
        (repairing(files=[]), NO_REPAIR_FILES),
        (repairing(files="spec/x.py"), NO_REPAIR_FILES),
        (repairing(files=[f"spec/t{n}.py" for n in range(21)]), TOO_MANY_REPAIR_FILES),
        (repairing(files=["../x.py"]), "'../x.py' isn't a relative path inside the repository."),
        (repairing(note=""), NO_REPAIR_NOTE),
    ],
    ids=["no-appeal", "no-files", "files-not-a-list", "too-many", "outside", "no-note"],
)
def test_a_repair_is_refused_for_its_arguments(arguments: dict[str, Any], refusal: str) -> None:
    assert read_repair_request(arguments) == ArgumentsRefused(refusal)


def test_a_referral_reads_as_its_appeal_and_reason() -> None:
    arguments = {"appeal": "A1", "reason": " It would assert another value. "}
    assert read_referral(arguments) == Referral("A1", "It would assert another value.")


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [({"appeal": "", "reason": "Why."}, NO_APPEAL), ({"appeal": "A1"}, NO_REFERRAL_REASON)],
    ids=["no-appeal", "no-reason"],
)
def test_a_referral_is_refused_for_its_arguments(arguments: dict[str, Any], refusal: str) -> None:
    assert read_referral(arguments) == ArgumentsRefused(refusal)


def test_an_unlanded_test_proof_is_repaired_alone_and_confirmed_at_its_reviewed_commit() -> None:
    proof = stored({TEST: "old", "spec/bug-regression/helper.py": "h"})
    texts = {TEST: "agreed", "spec/bug-regression/helper.py": "h"}

    subject = choose_repair_subject(TEST, SpecBase("spec", ()), (proof,), RepairCopy(texts, {}), ())

    assert subject == RepairSubject(TEST, "test", (TEST,), PYTEST, texts, "c1")


def test_a_landed_proof_is_confirmed_on_the_coders_work() -> None:
    proof = stored({TEST: "old"}, state="landed")

    subject = choose_repair_subject(
        TEST, SpecBase("spec", ()), (proof,), RepairCopy({TEST: "old"}, {}), ()
    )

    assert isinstance(subject, RepairSubject)
    assert subject.commit is None


def test_a_rule_proof_is_repaired_in_all_its_files() -> None:
    files = {RULE: "r", FLAG: "f", ACCEPT: "a"}

    subject = choose_repair_subject(
        FLAG, SpecBase("spec", ()), (stored(files, "rule"),), RepairCopy(files, {}), ()
    )

    assert isinstance(subject, RepairSubject)
    assert (subject.kind, subject.files, subject.texts) == ("rule", (RULE, FLAG, ACCEPT), files)


def test_a_folder_test_without_a_proof_runs_by_its_subfolders_command() -> None:
    commands = {"bug-regression": ("pytest", "spec/bug-regression")}

    subject = choose_repair_subject(
        TEST, SpecBase("spec", ()), (), RepairCopy({TEST: "base"}, commands), ()
    )

    assert subject == RepairSubject(
        TEST, "test", (TEST,), ("pytest", "spec/bug-regression"), {TEST: "base"}
    )


def test_a_folder_file_no_command_runs_cant_be_confirmed() -> None:
    commands = {"lint": ("ruff", "check")}
    assert choose_repair_subject(
        TEST, SpecBase("spec", ()), (), RepairCopy({}, commands), ()
    ) == word_no_command(TEST, "bug-regression")


LINT_RUFF = ("ruff", "check", "--ignore-noqa", "spec/lint")


LISTED = ("spec/orbit.toml", RULE, FLAG, ACCEPT, TEST)
RULE_ONLY = ("ruff", "check", "--config", "spec/lint/ruff.toml", "--ignore-noqa")


def session_rule(command: tuple[str, ...], state: ProofRecordState = "landed") -> StoredProof:
    rule = stored({RULE: "r", FLAG: "f", ACCEPT: "a"}, "rule", state)
    return replace(rule, proof=replace(rule.proof, command=command, task="1"))


def test_a_base_rule_held_by_a_session_rule_proof_runs_by_that_proofs_command() -> None:
    agreed = {FLAG: "agreed flag", TEST: "t"}
    session = (session_rule(RULE_ONLY),)

    subject = choose_repair_subject(
        RULE, SpecBase("spec", LISTED), (), RepairCopy(agreed, {"lint": LINT_RUFF}), session
    )

    assert subject == RepairSubject(
        RULE, "rule", (RULE, FLAG, ACCEPT), RULE_ONLY, {FLAG: "agreed flag"}, None
    )


def test_a_base_rule_runs_by_the_newest_live_session_rule_proof_holding_it() -> None:
    newer = ("ruff", "check", "--config", "spec/lint/newer.toml")
    retired = ("ruff", "check", "--config", "spec/lint/retired.toml")
    session = (
        session_rule(RULE_ONLY),
        session_rule(newer, "confirmed"),
        session_rule(retired, "retired"),
        stored({TEST: "t"}),
    )

    subject = choose_repair_subject(RULE, SpecBase("spec", LISTED), (), RepairCopy({}, {}), session)

    assert isinstance(subject, RepairSubject)
    assert subject.command == newer


def test_a_base_rule_no_session_rule_proof_holds_cant_be_confirmed() -> None:
    session = (stored({TEST: "t"}), session_rule(RULE_ONLY, "retired"))

    subject = choose_repair_subject(
        RULE, SpecBase("spec", LISTED), (), RepairCopy({}, {"lint": LINT_RUFF}), session
    )

    assert subject == word_no_rule_command(RULE)
    assert subject == (
        f"No rule proof of this session holds {RULE}, so Orbit knows no command running only"
        " that rule, and the lint folder's command runs every rule over the project; Orbit can't"
        " confirm a repair of it."
    )


def test_a_base_rule_while_the_session_proofs_are_unread_is_refused_for_that_reason() -> None:
    unread = ProofsUnread(word_repair_proofs_unread("database is locked"))

    subject = choose_repair_subject(
        RULE, SpecBase("spec", LISTED), (), RepairCopy({}, {"lint": LINT_RUFF}), unread
    )

    assert subject == unread.reason
    assert subject == (
        "Orbit couldn't read the session's proofs, so it doesn't know the command running only"
        " this rule and can't confirm your repair now; try repair_proof again: database is locked"
    )


def test_a_proof_held_or_regression_test_is_chosen_while_the_session_proofs_are_unread() -> None:
    unread = ProofsUnread("unread")
    held = stored({RULE: "r", FLAG: "f", ACCEPT: "a"}, "rule")
    commands = {"bug-regression": PYTEST}

    by_proof = choose_repair_subject(
        RULE, SpecBase("spec", LISTED), (held,), RepairCopy({}, {}), unread
    )
    regression = choose_repair_subject(
        TEST, SpecBase("spec", LISTED), (), RepairCopy({}, commands), unread
    )

    assert isinstance(by_proof, RepairSubject) and by_proof.kind == "rule"
    assert regression == RepairSubject(TEST, "test", (TEST,), PYTEST, {})


def test_a_base_rule_missing_an_example_is_refused_so_while_the_session_proofs_are_unread() -> None:
    subject = choose_repair_subject(
        RULE,
        SpecBase("spec", (RULE, FLAG)),
        (),
        RepairCopy({}, {"lint": LINT_RUFF}),
        ProofsUnread("unread"),
    )

    assert subject == word_no_examples(RULE)


def test_a_base_rule_missing_an_example_cant_be_confirmed() -> None:
    commands = {"lint": LINT_RUFF}

    subject = choose_repair_subject(
        RULE,
        SpecBase("spec", (RULE, FLAG)),
        (),
        RepairCopy({}, commands),
        (session_rule(RULE_ONLY),),
    )

    assert subject == word_no_examples(RULE)


def test_a_repair_naming_a_file_other_than_the_appealed_tests_is_refused() -> None:
    subject = RepairSubject(TEST, "test", (TEST,), PYTEST, {})

    assert refuse_repair_files((TEST,), subject) is None
    assert refuse_repair_files((TEST, "src/app.py"), subject) == (
        f"src/app.py isn't the appealed test's; a repair may edit only {TEST}."
    )


def test_a_repairs_texts_are_read_from_the_copys_changes() -> None:
    assert check_repair_texts((TEST,), {TEST: "new", "x": "y"}) == {TEST: "new"}
    assert check_repair_texts((TEST,), {TEST: None}) == (
        f"{TEST} isn't among your copy's changes; edit the test, then name it."
    )


@pytest.mark.parametrize(
    ("outcome", "verdict"),
    [
        (StepPassed("1 passed"), ProofConfirmed("1 passed")),
        (StepFailed("E assert 2 == 3", 1), ProofConfirmed("E assert 2 == 3")),
        (
            StepFailed("ImportError: no parse", 2),
            ProofRefused("The test failed before any test body ran: ImportError."),
        ),
        (
            StepFailed("boom", 3),
            ProofRefused("The test exited with status 3, not pytest's status for failing tests."),
        ),
        (StepKilled("killed"), ProofRefused("The test was killed.")),
        (StepFailed("no image"), ProofRefused("The test couldn't start:\n\nno image")),
    ],
    ids=["passed", "asserted", "nothing-ran", "odd-status", "killed", "unstarted"],
)
def test_a_landed_test_on_the_coders_work_must_pass_or_fail_on_an_assertion(
    outcome: StepOutcome, verdict: ProofConfirmed | ProofRefused
) -> None:
    assert check_test_ran(PYTEST, outcome) == verdict


@pytest.mark.parametrize(
    ("flag", "accept", "verdict"),
    [
        (StepFailed("flagged", 1), StepPassed("ok"), ProofConfirmed("ok")),
        (
            StepFailed("flagged", 1),
            StepFailed("flagged", 1),
            ProofRefused("The rule flagged its accept example, which it must pass."),
        ),
        (
            StepPassed("ok"),
            StepPassed("ok"),
            ProofRefused("The rule passed its flag example, which it must flag."),
        ),
    ],
    ids=["both-right", "accept-flagged", "flag-passed"],
)
def test_a_repaired_rule_must_flag_its_flag_example_and_accept_its_accept_example(
    flag: StepOutcome, accept: StepOutcome, verdict: ProofConfirmed | ProofRefused
) -> None:
    assert check_rule_examples(flag, accept) == verdict
