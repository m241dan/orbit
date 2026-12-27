from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.finding_verdicts import (
    NO_NOTE,
    NO_VERDICT,
    NOT_JUDGING,
    NOT_MARKED_LANDED,
    OWN_FINDINGS_HEADING,
    RETIRED_PROOF,
    VERDICT_CHECK_TEMPLATE,
    BookedTask,
    GroupChoice,
    PendingReopenings,
    ProofFailedAt,
    ProofPassedAt,
    ProofRecheck,
    ProofUndecidedAt,
    Reopening,
    Verdict,
    add_reopenings,
    build_verdict_check_values,
    choose_review_group,
    give_verdict,
    judge_landed_run,
    judge_landed_runs,
    list_landed_proofs,
    list_reopenings,
    list_unjudged,
    mark_reopened,
    mark_undecided,
    read_verdict,
    refuse_unjudged,
    refuse_verdict,
    word_failed_proof,
    word_own_findings,
    word_verdict_recorded,
)
from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    NOT_APPLICABLE_PROOF,
    BatchReview,
    CommitReview,
    Finding,
    FixedFinding,
    OwnFinding,
    ReviewGroup,
    ReviewJob,
    add_own,
    kept_groups,
    list_fixed_findings,
)
from orbit.agent.domain.triggers import render_template
from orbit.agent.domain.verification import StepFailed, StepKilled, StepOutcome, StepPassed
from orbit.protocol import TaskSpec, TaskState

TEST_FILE = "spec/bug-regression/test_parse.py"
HIDDEN_FILE = "spec/bug-regression/test_parse_hidden.py"

CRASH = Finding(
    id="F2",
    role="bugs-reviewer",
    title="parse() crashes on empty input",
    body="parse('') raises IndexError in src/parse.py.",
    severity="blocking",
    outcome="fixed",
    task="5",
    reported_in="3",
    kind="unhandled_failure",
    proof="proven",
    proof_note="A test feeding parse('') fails on main.",
    proof_kind="test",
)

PROOF = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F2",
    commit="1a2b3c4d5e",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == []\n"},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="It fails on main.",
    output="E   IndexError: list index out of range\n1 failed",
    at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
    task="5",
    hidden={HIDDEN_FILE: "def test_parse_blank():\n    assert parse(' ') == []\n"},
)

APPEAL = Appeal(
    id="A1",
    task="5",
    test=TEST_FILE,
    kind="behaviour",
    reason="Empty input should give None, not a list.",
    state="answered",
    verdict="keep",
    note="An empty list is what callers expect.",
    answered_by="planner",
)

FIXED = FixedFinding("batch-1", CRASH)


def test_own_findings_list_each_in_full_with_its_proof_result_and_answered_appeal() -> None:
    briefing = word_own_findings((FIXED,), (StoredProof(1, PROOF),), (APPEAL,), ())
    assert briefing == "\n".join(
        [
            OWN_FINDINGS_HEADING,
            "",
            "F2 · blocking · unhandled_failure: parse() crashes on empty input",
            "parse('') raises IndexError in src/parse.py.",
            "Proof: proven.",
            "A test feeding parse('') fails on main.",
            f"Command: uv run pytest {TEST_FILE}",
            f"Files: {TEST_FILE}",
            "Confirmed failing at 1a2b3c4, before its fix:",
            "E   IndexError: list index out of range",
            "1 failed",
            NOT_MARKED_LANDED,
            f"Appeal A1 (behaviour) of {TEST_FILE}: Empty input should give None, not a list.",
            "Answer: keep: An empty list is what callers expect.",
        ]
    )


def test_own_findings_never_show_a_proofs_hidden_variant() -> None:
    briefing = word_own_findings((FIXED,), (StoredProof(1, PROOF),), (), ())
    assert "hidden" not in briefing
    assert "parse(' ')" not in briefing


def test_a_landed_proof_last_ran_passing_as_its_fix_landed() -> None:
    landed = StoredProof(1, replace(PROOF, state="landed"))
    briefing = word_own_findings((FIXED,), (landed,), (), ())
    assert "Last run: passed as its fix landed." in briefing
    assert "IndexError: list" not in briefing


def test_a_proof_not_marked_landed_never_claims_its_confirmation_as_the_last_run() -> None:
    briefing = word_own_findings((FIXED,), (StoredProof(1, PROOF),), (), ())
    assert "Last run" not in briefing
    assert "as its fix landed" not in briefing
    assert NOT_MARKED_LANDED in briefing


def test_a_retired_proof_says_it_no_longer_runs_without_its_confirmation_output() -> None:
    retired = StoredProof(1, replace(PROOF, state="retired"))
    briefing = word_own_findings((FIXED,), (retired,), (), ())
    assert f"Files: {TEST_FILE}\n{RETIRED_PROOF}" in briefing
    assert "IndexError: list" not in briefing
    assert "Last run" not in briefing


def test_own_findings_take_the_latest_proof_of_that_finding_in_that_review() -> None:
    other_review = StoredProof(1, replace(PROOF, batch="batch-7", command=("other",)))
    older = StoredProof(2, replace(PROOF, command=("older",)))
    briefing = word_own_findings((FIXED,), (other_review, older, StoredProof(3, PROOF)), (), ())
    assert f"Command: uv run pytest {TEST_FILE}" in briefing
    assert "older" not in briefing
    assert "other" not in briefing


@pytest.mark.parametrize(
    ("appeal", "answer"),
    [
        (replace(APPEAL, state="open", verdict=None, note=""), "Answer: not yet."),
        (
            replace(APPEAL, state="repairing", verdict=None, note="", repairer="8"),
            "Answer: not yet; a prover is repairing the test.",
        ),
    ],
)
def test_an_unanswered_appeal_says_so(appeal: Appeal, answer: str) -> None:
    briefing = word_own_findings((FIXED,), (StoredProof(1, PROOF),), (appeal,), ())
    assert briefing.endswith(answer)


def test_an_appeal_of_another_test_is_left_out() -> None:
    other = replace(APPEAL, test="spec/bug-regression/test_other.py")
    briefing = word_own_findings((FIXED,), (StoredProof(1, PROOF),), (other,), ())
    assert "Appeal" not in briefing


@pytest.mark.parametrize(
    ("finding", "lines"),
    [
        (
            replace(CRASH, proof=None, proof_note=None, kind=None),
            ["F2 · blocking: parse() crashes on empty input", "Proof: none; proving didn't run"],
        ),
        (replace(CRASH, proof="not_applicable"), [NOT_APPLICABLE_PROOF]),
        (replace(CRASH, proof="pending"), ["Proof: pending."]),
        (replace(CRASH, proof="unproven", proof_note="No prover ran."), ["Proof: unproven.\nNo"]),
    ],
)
def test_an_unproven_finding_is_listed_with_its_proof_state_and_no_proof(
    finding: Finding, lines: list[str]
) -> None:
    briefing = word_own_findings((FixedFinding("batch-1", finding),), (), (), ())
    assert all(line in briefing for line in lines)
    assert "Command:" not in briefing


def test_no_own_findings_brief_nothing() -> None:
    assert word_own_findings((), (StoredProof(1, PROOF),), (APPEAL,), ()) == ""


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (
            {"id": " F2 ", "verdict": "resolved", "note": " It checks the length. "},
            Verdict("F2", "resolved", "It checks the length."),
        ),
        (
            {"id": "F2", "verdict": "unresolved", "note": "Only the test's input."},
            Verdict("F2", "unresolved", "Only the test's input."),
        ),
        ({"id": "F2", "verdict": "resolved", "note": "  "}, ArgumentsRefused(NO_NOTE)),
        ({"id": "F2", "verdict": "resolved"}, ArgumentsRefused(NO_NOTE)),
        ({"id": "F2", "verdict": "fixed", "note": "Yes."}, ArgumentsRefused(NO_VERDICT)),
    ],
)
def test_a_verdict_is_read_from_its_arguments(
    arguments: dict[str, Any], expected: Verdict | ArgumentsRefused
) -> None:
    assert read_verdict(arguments) == expected


SOURCE = ReviewGroup(
    ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",))),
    findings=(replace(CRASH, id="F1", outcome="dismissed"), CRASH),
    stage="merging",
)

BATCH_JOB = ReviewJob(commits=("c5",), round=1, kind=BatchReview("batch-1", ("5",)))

JUDGING = ReviewGroup(
    BATCH_JOB,
    lenses=("6", "7"),
    findings=(Finding("F1", "tests-reviewer", "No test of it", "", "normal", reported_in="7"),),
    own=(OwnFinding("6", "batch-1", "F2"),),
)

GROUPS = {"batch-1": SOURCE, "batch-2": JUDGING}


def test_a_resolved_verdict_marks_the_finding_verified_with_its_note() -> None:
    judged = give_verdict(GROUPS, "batch-2", "6", Verdict("F2", "resolved", "It checks."))
    assert [(f.id, f.outcome, f.reason) for f in judged["batch-1"].findings] == [
        ("F1", "dismissed", None),
        ("F2", "verified", "It checks."),
    ]
    assert judged["batch-2"] == JUDGING


def test_an_unresolved_verdict_reopens_the_finding_as_an_undecided_one_of_the_batch() -> None:
    note = "Only the test's input is handled."
    judged = give_verdict(GROUPS, "batch-2", "6", Verdict("F2", "unresolved", note))
    assert judged["batch-1"].findings[1].outcome == "reopened"
    assert judged["batch-1"].findings[1].reason == note
    assert judged["batch-2"].findings[1] == Finding(
        id="F2",
        role="bugs-reviewer",
        title="Reopened: parse() crashes on empty input",
        body=f"{note}\n\nparse('') raises IndexError in src/parse.py.",
        severity="blocking",
        reported_in="6",
        kind="unhandled_failure",
        proof="proven",
        proof_note="A test feeding parse('') fails on main.",
        proof_kind="test",
    )


def test_a_verdict_is_refused_for_a_task_given_no_findings() -> None:
    assert refuse_verdict(GROUPS, "batch-2", "7", "F2") == NOT_JUDGING


def test_a_verdict_is_refused_for_a_finding_the_task_wasnt_given() -> None:
    assert refuse_verdict(GROUPS, "batch-2", "6", "F1") == (
        "F1 isn't one of your findings this batch fixes."
    )


def test_a_second_verdict_is_refused() -> None:
    judged = give_verdict(GROUPS, "batch-2", "6", Verdict("F2", "resolved", "It checks."))
    assert refuse_verdict(judged, "batch-2", "6", "F2") == "F2 already has a verdict."


def test_a_first_verdict_on_its_own_finding_is_taken() -> None:
    assert refuse_verdict(GROUPS, "batch-2", "6", "F2") is None


def test_completing_is_refused_naming_the_findings_left_without_a_verdict() -> None:
    verified = replace(SOURCE.findings[0], outcome="verified")
    two = {
        "batch-1": replace(SOURCE, findings=(verified, CRASH)),
        "batch-2": replace(JUDGING, own=(OwnFinding("6", "batch-1", "F1"), *JUDGING.own)),
    }
    assert list_unjudged(two, "batch-2", "6") == ("F2",)
    assert refuse_unjudged(two, "batch-2", "6") == (
        "Give each of your findings a verdict first: F2 has none. Call verify_finding for each."
    )


def test_completing_is_refused_naming_every_finding_left() -> None:
    other = replace(CRASH, id="F3")
    source = replace(SOURCE, findings=(*SOURCE.findings, other))
    judging = replace(JUDGING, own=(*JUDGING.own, OwnFinding("6", "batch-1", "F3")))
    assert refuse_unjudged({"batch-1": source, "batch-2": judging}, "batch-2", "6") == (
        "Give each of your findings a verdict first: F2, F3 have none. Call verify_finding for"
        " each."
    )


def test_completing_is_taken_once_each_finding_has_a_verdict_or_for_a_task_given_none() -> None:
    judged = give_verdict(GROUPS, "batch-2", "6", Verdict("F2", "unresolved", "No."))
    assert refuse_unjudged(judged, "batch-2", "6") is None
    assert refuse_unjudged(GROUPS, "batch-2", "7") is None


def test_a_finding_whose_review_is_gone_counts_as_judged() -> None:
    assert refuse_unjudged({"batch-2": JUDGING}, "batch-2", "6") is None


@pytest.mark.parametrize(
    ("verdict", "reply"),
    [
        ("resolved", "Recorded: F2 is verified."),
        ("unresolved", "Recorded: F2 is reopened for the merge pass."),
    ],
)
def test_a_recorded_verdict_is_worded(verdict: Any, reply: str) -> None:
    assert word_verdict_recorded(Verdict("F2", verdict, "Why.")) == reply


def fixing(task_id: str, fixes: str | None = None) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt="Fix it"), fixes=fixes)


def test_a_batch_fixes_the_findings_its_tasks_and_their_fixes_landed_by_lens() -> None:
    fit = replace(CRASH, id="F3", role="fit-reviewer", task="8")
    gave_up = replace(CRASH, id="F4", outcome="given_up")
    elsewhere = replace(CRASH, id="F5", task="9")
    source = replace(SOURCE, findings=(*SOURCE.findings, fit, gave_up, elsewhere))
    tasks = (fixing("5"), fixing("8", fixes="5"), fixing("9"))
    job = replace(BATCH_JOB, kind=BatchReview("batch-1", ("8",)))
    fixed = list_fixed_findings(job, {"batch-1": source}, tasks, {"bugs-reviewer", "fit-reviewer"})
    assert fixed == {
        "bugs-reviewer": (FixedFinding("batch-1", CRASH),),
        "fit-reviewer": (FixedFinding("batch-1", fit),),
    }


def test_a_lens_that_cant_give_verdicts_is_given_no_findings() -> None:
    tasks = (fixing("5"),)
    assert list_fixed_findings(BATCH_JOB, {"batch-1": SOURCE}, tasks, {"fit-reviewer"}) == {}


def test_a_commit_review_fixes_no_findings() -> None:
    tasks = (fixing("5"),)
    job = ReviewJob(commits=("c5",), round=0, kind=CommitReview(reviewed=("5",)))
    assert list_fixed_findings(job, {"batch-1": SOURCE}, tasks, {"bugs-reviewer"}) == {}


def test_a_lens_tasks_own_findings_are_added_once() -> None:
    added = add_own(JUDGING, "6", (FIXED, FixedFinding("batch-1", replace(CRASH, id="F3"))))
    assert added.own == (OwnFinding("6", "batch-1", "F2"), OwnFinding("6", "batch-1", "F3"))


def find_no_task(task_id: str) -> TaskState | None:
    return None


def test_a_review_whose_findings_a_kept_review_judges_is_kept_with_it() -> None:
    unrelated = replace(SOURCE, findings=())
    groups = {"batch-1": SOURCE, "batch-2": JUDGING, "batch-3": unrelated}
    assert kept_groups(groups, ("batch-2",), find_no_task) == {
        "batch-1": SOURCE,
        "batch-2": JUDGING,
    }


def test_a_judged_review_goes_once_the_review_judging_it_does() -> None:
    assert kept_groups(GROUPS, (), find_no_task) == {}


LANDED = replace(PROOF, state="landed")


def test_the_landed_proofs_of_the_fixed_findings_are_listed_and_no_others() -> None:
    other = FixedFinding("batch-1", replace(CRASH, id="F3"))
    unlanded = StoredProof(2, replace(PROOF, finding="F3"))
    retired = FixedFinding("batch-1", replace(CRASH, id="F4"))
    proofs = (
        StoredProof(1, LANDED),
        unlanded,
        StoredProof(3, replace(LANDED, finding="F4", state="retired")),
    )
    fixed = {"bugs-reviewer": (FIXED, other, retired)}
    assert list_landed_proofs(fixed, proofs) == (LANDED,)


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (StepPassed("1 passed"), ProofPassedAt(LANDED, "c9")),
        (StepFailed("E   assert 2 == 3", 1), ProofFailedAt(LANDED, "c9", "E   assert 2 == 3")),
        (StepKilled("Killed"), ProofFailedAt(LANDED, "c9", "Killed")),
        (
            StepFailed("podman: no such image"),
            ProofUndecidedAt(LANDED, "c9", "podman: no such image"),
        ),
    ],
)
def test_a_landed_proofs_run_is_judged_by_how_it_came_out(
    outcome: StepOutcome, expected: ProofRecheck
) -> None:
    assert judge_landed_run(LANDED, "c9", outcome) == expected


def test_each_landed_proof_is_judged_by_its_own_run_in_order() -> None:
    other = replace(LANDED, finding="F2")
    outcomes = (StepFailed("E   assert 2 == 3", 1), StepPassed("1 passed"))

    assert judge_landed_runs((LANDED, other), "c9", outcomes) == (
        ProofFailedAt(LANDED, "c9", "E   assert 2 == 3"),
        ProofPassedAt(other, "c9"),
    )


def test_every_landed_proof_is_marked_not_run_for_the_same_reason() -> None:
    other = replace(LANDED, finding="F2")

    assert mark_undecided((LANDED, other), "c9", "npm ci failed") == (
        ProofUndecidedAt(LANDED, "c9", "npm ci failed"),
        ProofUndecidedAt(other, "c9", "npm ci failed"),
    )


def test_a_failed_proofs_note_names_the_commit_and_the_end_of_its_output() -> None:
    failed = ProofFailedAt(LANDED, "9f8e7d6c5b", "\n" + "x" * 2000 + "\nE   assert 2 == 3\n")
    note = word_failed_proof(failed)
    assert note.startswith("Its proof fails at 9f8e7d6 after the fix landed: … ")
    assert note.endswith("x\nE   assert 2 == 3.")
    assert len(note) < 1600


FAILED_AT = ProofFailedAt(LANDED, "9f8e7d6c5b", "E   assert 2 == 3")
FAILED_NOTE = "Its proof fails at 9f8e7d6 after the fix landed: E   assert 2 == 3."


def test_a_finding_whose_proof_fails_again_is_marked_reopened_with_its_note() -> None:
    marked = mark_reopened(GROUPS, (FAILED_AT, ProofPassedAt(replace(LANDED, finding="F1"), "c")))
    assert [(f.id, f.outcome, f.reason) for f in marked["batch-1"].findings] == [
        ("F1", "dismissed", None),
        ("F2", "reopened", FAILED_NOTE),
    ]
    assert marked["batch-2"] == JUDGING


def test_only_failed_proofs_of_findings_still_held_are_reopenings() -> None:
    gone = ProofFailedAt(replace(LANDED, batch="batch-9"), "c", "failed")
    unrun = ProofUndecidedAt(replace(LANDED, finding="F1"), "c", "no habitat")
    assert list_reopenings(GROUPS, (FAILED_AT, gone, unrun)) == (Reopening(CRASH, FAILED_NOTE),)


def test_reopenings_join_a_group_as_undecided_findings_reported_in_the_task() -> None:
    added = add_reopenings(JUDGING, (Reopening(CRASH, FAILED_NOTE),), "7")
    assert added.findings[1] == Finding(
        id="F2",
        role="bugs-reviewer",
        title="Reopened: parse() crashes on empty input",
        body=f"{FAILED_NOTE}\n\nparse('') raises IndexError in src/parse.py.",
        severity="blocking",
        reported_in="7",
        kind="unhandled_failure",
        proof="proven",
        proof_note="A test feeding parse('') fails on main.",
        proof_kind="test",
    )


@pytest.mark.parametrize(
    ("recheck", "line"),
    [
        (ProofPassedAt(LANDED, "9f8e7d6c5b"), "Run at 9f8e7d6 after the batch landed: passed."),
        (
            ProofUndecidedAt(LANDED, "9f8e7d6c5b", "No habitat is ready."),
            "Run at 9f8e7d6 after the batch landed: not run: No habitat is ready.",
        ),
        (FAILED_AT, "Run at 9f8e7d6 after the batch landed: failed."),
    ],
)
def test_own_findings_show_how_a_landed_proof_came_out_after_the_batch(
    recheck: ProofRecheck, line: str
) -> None:
    other = ProofPassedAt(replace(LANDED, finding="F3"), "c")
    briefing = word_own_findings((FIXED,), (StoredProof(1, LANDED),), (), (other, recheck))
    assert briefing.endswith(f"Last run: passed as its fix landed.\n{line}")


LENS_7 = BookedTask("7", "lens")
OTHER_7 = BookedTask("7", "other")


@pytest.mark.parametrize(
    ("group", "members", "booked", "reopenings", "choice"),
    [
        (None, ("7",), LENS_7, "none", GroupChoice(ReviewGroup(BATCH_JOB), "7")),
        (None, ("7",), OTHER_7, "none", GroupChoice(None, None)),
        (None, ("7",), OTHER_7, "pending", GroupChoice(None, None)),
        (None, ("6", "7"), OTHER_7, "none", GroupChoice(ReviewGroup(BATCH_JOB), "7")),
        (None, ("7",), None, "pending", GroupChoice(ReviewGroup(BATCH_JOB), "7")),
        (None, (), None, "pending", GroupChoice(ReviewGroup(BATCH_JOB), None)),
        (None, ("7",), None, "none", GroupChoice(None, None)),
        (JUDGING, ("7",), OTHER_7, "none", GroupChoice(JUDGING, "7")),
        (JUDGING, ("7",), None, "pending", GroupChoice(JUDGING, "7")),
        (JUDGING, ("7",), None, "none", GroupChoice(None, None)),
    ],
    ids=[
        "a lens task keeps a group it reports in",
        "a lone task of another role keeps none",
        "a lone task of another role leaves its reopenings over",
        "a task among several members keeps a group",
        "leftover reopenings open a group reported in the lone member",
        "leftover reopenings with no members open a group reported in no task",
        "no booked task and no reopenings keep none",
        "a booked task reuses the existing group",
        "leftover reopenings reuse the existing group",
        "no booked task and no reopenings leave the existing group alone",
    ],
)
def test_a_batch_review_keeps_a_group_and_a_reporter_by_its_booking(
    group: ReviewGroup | None,
    members: tuple[str, ...],
    booked: BookedTask | None,
    reopenings: PendingReopenings,
    choice: GroupChoice,
) -> None:
    assert choose_review_group(group, BATCH_JOB, members, booked, reopenings) == choice


def test_a_verdict_only_checks_brief_asks_for_verdicts_on_its_own_findings_alone() -> None:
    job = ReviewJob(("c1", "c2"), 2, BatchReview("batch-4"))
    values = {**build_verdict_check_values(job), "own_findings": "F1 · normal · other: Crash"}
    assert render_template(VERDICT_CHECK_TEMPLATE, values) == (
        "Check the fixes of your findings in the 2 commits made for review batch-4. This is the"
        " last round of review, so it's a verdict-only check: give each finding below a verdict"
        " with verify_finding, report nothing new and review nothing else.\n\n"
        "F1 · normal · other: Crash"
    )
