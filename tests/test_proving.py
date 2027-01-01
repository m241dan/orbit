from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.domain.proving import (
    PROOF_SKIPPED_KINDS,
    CannotProve,
    FinishProving,
    MergeReview,
    ProofChoice,
    QueueProvers,
    ReviewStep,
    add_prover,
    build_finding_values,
    can_say_unproven,
    choose_findings_to_prove,
    choose_review_step,
    count_proofs,
    find_proved_finding,
    finish_proving,
    is_proven_by,
    is_proving_done,
    is_review_due,
    link_proved_finding,
    mark_proven,
    mark_unproven,
    read_cannot_prove,
    start_proving,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    BatchReview,
    CommitReview,
    Finding,
    KnowledgeReview,
    OwnReview,
    ProofState,
    ReviewGroup,
    ReviewJob,
    Severity,
    SuperReview,
    set_review,
)
from orbit.agent.domain.roles import Role
from orbit.protocol import (
    DUPLICATE_RULE_KIND,
    MISPLACED_RULE_KIND,
    STALE_DOCS_KIND,
    UNHANDLED_FAILURE_KIND,
    WEAK_TEST_KIND,
    FindingKind,
    ProvedFinding,
    TaskSpec,
    TaskState,
    TaskStatus,
)


def test_cannot_prove_reads_the_finding_and_the_reason_stripped() -> None:
    arguments = {"finding": " F2 ", "reason": "  The case can't happen.\n"}
    assert read_cannot_prove(arguments) == CannotProve("F2", "The case can't happen.")


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        ({"finding": "  ", "reason": "No case fails."}, "Name the finding, such as F2."),
        ({"reason": "No case fails."}, "Name the finding, such as F2."),
        ({"finding": "F2", "reason": " \n"}, "Say why you couldn't prove it."),
        ({"finding": "F2"}, "Say why you couldn't prove it."),
        ({}, "Name the finding, such as F2."),
    ],
)
def test_cannot_prove_refuses_an_empty_finding_or_reason(
    arguments: dict[str, Any], refusal: str
) -> None:
    assert read_cannot_prove(arguments) == ArgumentsRefused(refusal)


BUGS = "bugs-reviewer"
FIT = "fit-reviewer"
COMMIT = ReviewJob(commits=("1a2b3c4d5e",), round=0, kind=CommitReview(reviewed=("1",)))
BATCH = ReviewJob(commits=("c1", "9f8e7d6c5b"), round=1, kind=BatchReview("batch-2"))
PROVABLE = Role(instructions="Look.", verify=False, provable=True)
ROLES = {BUGS: PROVABLE, FIT: Role(instructions="Look.", verify=False)}


def found(
    number: int,
    role: str = BUGS,
    severity: Severity = "normal",
    kind: FindingKind | None = UNHANDLED_FAILURE_KIND,
) -> Finding:
    return Finding(
        id=f"F{number}", role=role, title=f"Bug {number}", body="Why.", severity=severity, kind=kind
    )


def reviewed(*findings: Finding, job: ReviewJob = COMMIT) -> ReviewGroup:
    return ReviewGroup(job, lenses=("2",), ended=("2",), findings=findings)


def proofs(group: ReviewGroup) -> list[tuple[str, ProofState | None, str | None, str | None]]:
    return [(f.id, f.proof, f.proof_note, f.prover) for f in group.findings]


@pytest.mark.parametrize("job", [COMMIT, BATCH])
def test_a_provable_lenses_findings_are_proved_blocking_first_then_as_reported(
    job: ReviewJob,
) -> None:
    group = reviewed(found(1), found(2), found(3, severity="blocking"), job=job)
    assert choose_findings_to_prove(group, ROLES, 10) == ProofChoice(prove=("F3", "F1", "F2"))


@pytest.mark.parametrize(
    "job",
    [
        ReviewJob(commits=("c1",), round=0, kind=SuperReview()),
        ReviewJob(commits=("c1",), round=0, kind=KnowledgeReview()),
        ReviewJob(commits=("c1",), round=0, kind=OwnReview("lessons")),
        set_review("mutation", "c1"),
    ],
)
def test_a_review_not_of_a_commit_or_a_batch_proves_nothing_at_all(job: ReviewJob) -> None:
    group = reviewed(found(1), found(2, role=FIT), job=job)
    assert choose_findings_to_prove(group, ROLES, 10) == ProofChoice()


def test_a_background_sets_review_proves_nothing_even_of_a_blocking_finding() -> None:
    group = reviewed(found(1, severity="blocking"), found(2), job=set_review("fuzz", "c1"))
    assert choose_findings_to_prove(group, ROLES, 10) == ProofChoice()


@pytest.mark.parametrize("kind", sorted(PROOF_SKIPPED_KINDS))
def test_a_finding_of_a_skipped_kind_is_proved_only_when_blocking(kind: str) -> None:
    group = reviewed(found(1, kind=kind), found(2, severity="blocking", kind=kind))
    assert choose_findings_to_prove(group, ROLES, 10) == ProofChoice(
        prove=("F2",), not_applicable=("F1",)
    )


def test_the_skipped_kinds_are_the_four_whose_code_still_behaves() -> None:
    assert {
        MISPLACED_RULE_KIND,
        DUPLICATE_RULE_KIND,
        STALE_DOCS_KIND,
        WEAK_TEST_KIND,
    } == PROOF_SKIPPED_KINDS


def test_a_finding_with_no_kind_is_provable() -> None:
    group = reviewed(found(1, kind=None))
    assert choose_findings_to_prove(group, ROLES, 10).prove == ("F1",)


def test_a_finding_of_a_lens_not_provable_or_of_a_role_gone_is_not_applicable() -> None:
    group = reviewed(found(1, role=FIT), found(2, role="gone-reviewer"), found(3))
    assert choose_findings_to_prove(group, ROLES, 10) == ProofChoice(
        prove=("F3",), not_applicable=("F1", "F2")
    )


def test_provable_findings_past_the_limit_are_over_the_cap() -> None:
    group = reviewed(found(1), found(2), found(3, severity="blocking"))
    assert choose_findings_to_prove(group, ROLES, 2) == ProofChoice(
        prove=("F3", "F1"), over_cap=("F2",)
    )


def test_a_limit_of_0_proves_none_and_puts_every_provable_finding_over_the_cap() -> None:
    group = reviewed(found(1), found(2, role=FIT))
    assert choose_findings_to_prove(group, ROLES, 0) == ProofChoice(
        over_cap=("F1",), not_applicable=("F2",)
    )


def test_a_findings_values_name_it_its_lens_the_commit_shortened_and_the_spec_folder() -> None:
    finding = found(2, severity="blocking")
    assert build_finding_values(finding, "1a2b3c4d5e", "orbit-spec") == {
        "finding": "F2",
        "title": "Bug 2",
        "body": "Why.",
        "lens": BUGS,
        "severity": "blocking",
        "kind": UNHANDLED_FAILURE_KIND,
        "commit": "1a2b3c4",
        "spec": "orbit-spec",
    }


def test_a_finding_with_no_kind_gives_an_empty_kind() -> None:
    assert build_finding_values(found(1, kind=None), "c1", "spec")["kind"] == ""


def test_a_finding_reopened_with_its_proof_state_is_left_out_of_the_choice() -> None:
    reopened = replace(found(2), proof="proven", proof_note="It fails on main.")
    unproven = replace(found(3, role=FIT), proof="unproven")
    group = reviewed(found(1), reopened, unproven, found(4, role=FIT), job=BATCH)
    assert choose_findings_to_prove(group, ROLES, 10) == ProofChoice(
        prove=("F1",), not_applicable=("F4",)
    )


def test_starting_to_prove_leaves_a_finding_whose_proof_state_is_decided_as_it_is() -> None:
    reopened = replace(found(2), proof="proven", proof_note="It fails on main.")
    group = add_prover(reviewed(found(1), reopened, job=BATCH), "F1", "7")
    started = start_proving(group, ProofChoice(prove=("F1",)), 2)
    assert proofs(started) == [
        ("F1", "pending", None, "7"),
        ("F2", "proven", "It fails on main.", None),
    ]


def test_adding_a_prover_books_it_for_its_finding_once() -> None:
    group = add_prover(add_prover(reviewed(found(1), found(2)), "F2", "7"), "F2", "7")
    assert group.provers == ("7",)
    assert [f.prover for f in group.findings] == [None, "7"]


def test_starting_to_prove_marks_each_finding_by_the_choice_and_its_prover() -> None:
    group = add_prover(reviewed(found(1), found(2), found(3), found(4, role=FIT)), "F1", "7")
    choice = ProofChoice(prove=("F1", "F2"), over_cap=("F3",), not_applicable=("F4",))
    started = start_proving(group, choice, 2)
    assert started.stage == "proving"
    assert proofs(started) == [
        ("F1", "pending", None, "7"),
        ("F2", "unproven", "No prover was queued for it.", None),
        ("F3", "unproven", "Past proofs_per_review (2): not proved.", None),
        ("F4", "not_applicable", None, None),
    ]


def proving(*findings: Finding, provers: tuple[str, ...] = ("7",)) -> ReviewGroup:
    return replace(reviewed(*findings), stage="proving", provers=provers)


PENDING = replace(found(1), proof="pending", prover="7")


def test_only_the_prover_of_a_pending_finding_in_a_proving_review_can_say_it_is_unproven() -> None:
    group = proving(PENDING, replace(found(2), proof="pending", prover="8"), provers=("7", "8"))
    assert can_say_unproven(group, "7", "F1")
    assert not can_say_unproven(group, "7", "F2")
    assert not can_say_unproven(group, "2", "F1")
    assert not can_say_unproven(group, "7", "F9")
    assert not can_say_unproven(None, "7", "F1")
    assert not can_say_unproven(replace(group, stage="merging"), "7", "F1")
    assert not can_say_unproven(mark_unproven(group, "F1", "No."), "7", "F1")


def test_marking_a_finding_unproven_keeps_the_note_and_leaves_the_others() -> None:
    group = mark_unproven(proving(PENDING, found(2)), "F1", "The case can't happen.")
    assert proofs(group) == [
        ("F1", "unproven", "The case can't happen.", "7"),
        ("F2", None, None, None),
    ]


def test_proving_is_done_once_every_prover_of_a_proving_review_has_ended() -> None:
    group = proving(PENDING, provers=("7", "8"))
    assert not is_proving_done(group)
    assert not is_proving_done(replace(group, ended=("2", "7")))
    assert is_proving_done(replace(group, ended=("2", "7", "8")))
    assert not is_proving_done(replace(group, ended=("2", "7", "8"), stage="merging"))


CHOSEN = ProofChoice(prove=("F1",))


@pytest.mark.parametrize(
    ("group", "choice", "step"),
    [
        (reviewed(found(1)), ProofChoice(), MergeReview()),
        (reviewed(found(1)), ProofChoice(not_applicable=("F1",)), MergeReview()),
        (reviewed(found(1)), CHOSEN, QueueProvers(CHOSEN)),
        (replace(reviewed(found(1)), provers=("7",)), CHOSEN, MergeReview()),
        (replace(proving(PENDING), ended=("2", "7")), CHOSEN, FinishProving()),
        (replace(proving(PENDING), ended=("2", "7")), ProofChoice(), FinishProving()),
    ],
    ids=[
        "no findings chosen",
        "every finding not applicable",
        "findings chosen and no provers yet",
        "provers already set, as when restored and fanned in again",
        "proving done",
        "proving done with nothing chosen",
    ],
)
def test_a_due_reviews_next_step_follows_its_proof_choice_and_provers(
    group: ReviewGroup, choice: ProofChoice, step: ReviewStep
) -> None:
    assert choose_review_step(group, choice) == step


@pytest.mark.parametrize(
    ("group", "due"),
    [
        (reviewed(found(1)), True),
        (replace(reviewed(found(1)), ended=()), False),
        (replace(reviewed(found(1)), lenses=(), ended=()), False),
        (proving(PENDING), False),
        (replace(proving(PENDING), ended=("2", "7")), True),
        (replace(reviewed(found(1)), stage="merging"), False),
    ],
    ids=[
        "lenses over",
        "a lens still running",
        "no lenses",
        "a prover still running",
        "every prover over",
        "already merging",
    ],
)
def test_a_review_is_due_once_its_lenses_or_its_provers_have_all_ended(
    group: ReviewGroup, due: bool
) -> None:
    assert is_review_due(group) == due


def prover(status: TaskStatus, reason: str = "", detail: str = "") -> TaskState:
    task = TaskSpec(prompt="Prove F1.", role="prover")
    return TaskState(id="7", task=task, status=status, reason=reason, reason_detail=detail)


@pytest.mark.parametrize(
    ("state", "note"),
    [
        (
            prover("error", "Error: agent-4 ran out of time", "agent-4 ran out of time.\nMore."),
            "The prover's task ended in error: agent-4 ran out of time.",
        ),
        (prover("error"), "The prover's task ended in error."),
        (prover("gave_up", "Gave up: No way in", "No way in"), "The prover gave up: No way in."),
        (
            prover("cancelled", "Review stopped by you"),
            "The prover's task was stopped: Review stopped by you.",
        ),
        (prover("completed"), "The prover's task ended without proving it."),
        (None, "The prover's task was removed."),
    ],
)
def test_finishing_proving_makes_a_pending_finding_unproven_saying_how_its_prover_ended(
    state: TaskState | None, note: str
) -> None:
    group = proving(PENDING, replace(found(2), proof="not_applicable"))
    finished = finish_proving(group, {"7": state})
    assert proofs(finished) == [
        ("F1", "unproven", note, "7"),
        ("F2", "not_applicable", None, None),
    ]


def test_finishing_proving_leaves_a_finding_already_unproven_with_its_own_note() -> None:
    group = mark_unproven(proving(PENDING), "F1", "The case can't happen.")
    finished = finish_proving(group, {"7": prover("completed")})
    assert proofs(finished) == [("F1", "unproven", "The case can't happen.", "7")]


SECURITY = "security-reviewer"
LOGIC = "logic-reviewer"
NO_PROOFS = {
    "proven_test": 0,
    "proven_rule": 0,
    "unproven": 0,
    "not_applicable": 0,
    "over_cap": 0,
}


def test_proving_counts_each_lenses_findings_by_the_kind_of_proof_or_how_they_went_unproven() -> (
    None
):
    group = reviewed(
        replace(found(1), proof="proven", prover="7", proof_kind="test"),
        replace(found(2, role=SECURITY), proof="proven", prover="8", proof_kind="rule"),
        replace(found(3, role=LOGIC), proof="unproven", prover="9"),
        replace(found(4, role=LOGIC), proof="unproven", proof_cap="over_cap"),
        replace(found(5, role=FIT), proof="not_applicable"),
    )

    assert count_proofs(group) == {
        BUGS: NO_PROOFS | {"proven_test": 1},
        SECURITY: NO_PROOFS | {"proven_rule": 1},
        LOGIC: NO_PROOFS | {"unproven": 1, "over_cap": 1},
        FIT: NO_PROOFS | {"not_applicable": 1},
    }


def test_a_review_proving_never_reached_counts_no_proofs() -> None:
    assert count_proofs(reviewed(found(1), found(2, role=FIT))) == {}


def test_a_proven_finding_saved_without_its_kind_counts_as_neither_kind() -> None:
    group = reviewed(
        replace(found(1), proof="proven", prover="7"), replace(found(2), proof="pending")
    )
    assert count_proofs(group) == {BUGS: NO_PROOFS}


def test_proving_started_counts_the_findings_past_the_cap_apart_from_the_unproven() -> None:
    group = add_prover(reviewed(found(1), found(2), found(3)), "F1", "7")
    choice = ProofChoice(prove=("F1", "F2"), over_cap=("F3",))
    started = start_proving(group, choice, 2)
    assert [f.proof_cap for f in started.findings] == ["within_cap", "within_cap", "over_cap"]
    assert count_proofs(started) == {BUGS: NO_PROOFS | {"unproven": 1, "over_cap": 1}}


def test_a_finding_proven_counts_by_the_kind_of_proof_that_proved_it() -> None:
    group = proving(PENDING, replace(found(2), proof="pending", prover="8"), provers=("7", "8"))
    proven = mark_proven(mark_proven(group, "7", "F1", "test", "A."), "8", "F2", "rule", "B.")
    assert [f.proof_kind for f in proven.findings] == ["test", "rule"]
    assert count_proofs(proven) == {BUGS: NO_PROOFS | {"proven_test": 1, "proven_rule": 1}}


def test_a_finding_is_proven_by_its_own_prover_only_once_proven() -> None:
    group = proving(PENDING, replace(found(2), proof="pending", prover="8"), provers=("7", "8"))
    proven = mark_proven(group, "7", "F1", "test", "Proved by a test.")
    assert is_proven_by(proven, "7", "F1")
    assert not is_proven_by(group, "7", "F1")
    assert not is_proven_by(proven, "8", "F1")
    assert not is_proven_by(proven, "8", "F2")


def test_a_provers_finding_is_the_one_it_was_booked_for() -> None:
    group = add_prover(reviewed(found(1), found(2)), "F2", "7")
    assert find_proved_finding(group, "7") == replace(found(2), prover="7")
    assert find_proved_finding(group, "8") is None


def test_a_provers_task_proves_the_finding_of_the_lens_task_that_reported_it() -> None:
    finding = Finding("F2", "bugs-reviewer", "Crash", "", "normal", reported_in="7")
    assert link_proved_finding(finding) == ProvedFinding(task="7", finding="F2")


def test_a_finding_no_lens_task_reported_links_no_prover_to_it() -> None:
    assert link_proved_finding(Finding("F2", "bugs-reviewer", "Crash", "", "normal")) is None
