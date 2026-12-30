from dataclasses import replace

import pytest

from orbit.agent.domain.merge_holds import (
    BLOCKING_REASON,
    NONE_LIFTED,
    AnyHold,
    BlockingTask,
    FindingFix,
    FindingHold,
    FixedBy,
    FixReview,
    Hold,
    HoldDecision,
    LensFiling,
    add_lift,
    decide_blocking,
    decide_failure,
    decide_filing,
    decide_fix_review,
    decide_proven_fix,
    decide_reopened_fix,
    decide_unreviewed,
    filter_finding_holds,
    filter_set_holds,
    find_hold,
    fold_holds,
    keep_holds,
    view_hold,
    word_finding_held,
    word_finding_rechecked,
    word_finding_resumed,
    word_finding_step_in,
    word_released,
    word_unchecked,
)
from orbit.protocol import BUGS_REVIEWER, MergeHold

STRESS = Hold("stress", "1a2b3c4d5e", "Stress tests", "2 failed", 1)
CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d5e", "Fix the crash", None)

HELD = FindingHold(BUGS_REVIEWER, "1a2b3c4d5e", "Fix the crash", "9", "batch-2")

AGAIN = BlockingTask(BUGS_REVIEWER, "c9", "Fix the crash again", "batch-2")


def test_the_notices_name_the_lens_the_short_commit_the_title_and_the_fixes_tried() -> None:
    assert word_finding_held(HELD, "queued") == (
        "Merges held: a blocking finding from bugs-reviewer in 1a2b3c4: Fix the crash. Its fix is"
        " queued first."
    )
    assert word_finding_resumed(BUGS_REVIEWER) == (
        "Merges resumed: the finding from bugs-reviewer is fixed."
    )
    assert word_finding_step_in(BUGS_REVIEWER, 3) == (
        "The finding from bugs-reviewer still holds after 3 fixes; merges stay held. Release with"
        " ctrl+f or fix it yourself."
    )
    assert word_unchecked(BUGS_REVIEWER) == (
        "The finding from bugs-reviewer can't be checked by a review; merges stay held. Release"
        " with ctrl+f or fix it yourself."
    )


def test_the_rechecked_notice_says_a_review_checks_the_finding_once_its_fix_lands() -> None:
    assert word_finding_rechecked(BUGS_REVIEWER) == (
        "The finding from bugs-reviewer will be checked again by a review once its fix lands."
    )


def test_the_step_in_notice_after_one_fix_names_it_singular() -> None:
    assert word_finding_step_in(BUGS_REVIEWER, 1) == (
        "The finding from bugs-reviewer still holds after 1 fix; merges stay held. Release with"
        " ctrl+f or fix it yourself."
    )


def test_a_release_by_hand_names_the_sets_not_passed_and_the_findings_not_fixed() -> None:
    assert word_released((), ("security-reviewer", BUGS_REVIEWER)) == (
        "Merges resumed by hand; the findings from security-reviewer and bugs-reviewer aren't"
        " fixed."
    )
    assert word_released((), (BUGS_REVIEWER,)) == (
        "Merges resumed by hand; the finding from bugs-reviewer isn't fixed."
    )
    assert word_released(("stress",), (BUGS_REVIEWER,)) == (
        "Merges resumed by hand; stress hasn't passed and the finding from bugs-reviewer isn't"
        " fixed."
    )


def test_a_blocking_task_filed_holds_merges_with_its_notice() -> None:
    assert decide_filing((STRESS,), CRASH, 3) == "held"
    assert decide_blocking(
        (STRESS,), CRASH, FindingFix("9", "batch-2", "queued"), 3
    ) == HoldDecision((STRESS, HELD), (word_finding_held(HELD, "queued"),))


def test_the_held_notice_of_a_fix_added_as_a_draft_says_it_waits_for_the_user() -> None:
    assert word_finding_held(HELD, "draft") == (
        "Merges held: a blocking finding from bugs-reviewer in 1a2b3c4: Fix the crash. Its fix"
        " waits first as a draft for the user to accept."
    )


def test_a_blocking_task_filed_as_a_draft_holds_merges_with_the_draft_notice() -> None:
    assert decide_blocking(
        (STRESS,), CRASH, FindingFix("9", "batch-2", "draft"), 3
    ) == HoldDecision((STRESS, HELD), (word_finding_held(HELD, "draft"),))


def test_a_blocking_task_from_its_fixs_review_by_its_lens_fixes_the_hold_again() -> None:
    assert decide_filing((HELD,), AGAIN, 3) == "fixed_again"
    again = replace(HELD, task="12", batch="batch-4", fixes=2)
    assert decide_blocking(
        (HELD, STRESS), AGAIN, FindingFix("12", "batch-4", "queued"), 3
    ) == HoldDecision((STRESS, again))


BOTH = BlockingTask("security-reviewer", "c9", "Escape and fix", "batch-2", (BUGS_REVIEWER,))


def test_a_blocking_task_listing_its_lens_after_another_fixes_the_hold_again() -> None:
    assert BOTH.lenses == ("security-reviewer", BUGS_REVIEWER)
    assert decide_filing((HELD,), BOTH, 3) == "fixed_again"
    again = replace(HELD, task="12", batch="batch-4", fixes=2)
    assert decide_blocking((HELD,), BOTH, FindingFix("12", "batch-4", "queued"), 3) == HoldDecision(
        (again,)
    )


def test_a_blocking_task_listing_its_lens_after_another_past_the_limit_steps_in() -> None:
    spent = replace(HELD, fixes=3)
    assert decide_filing((spent,), BOTH, 3) == "stepped_in"
    assert decide_blocking(
        (spent,), BOTH, FindingFix("12", "batch-4", "queued"), 3
    ) == HoldDecision((replace(spent, batch=None),), (word_finding_step_in(BUGS_REVIEWER, 3),))


def test_the_review_of_the_batch_fixed_again_afterwards_doesnt_lift_the_hold() -> None:
    again = decide_blocking((HELD,), BOTH, FindingFix("12", "batch-4", "queued"), 3)
    lenses = frozenset({BUGS_REVIEWER, "security-reviewer"})
    review = FixReview("batch-2", lenses, lenses, "completed")
    assert decide_fix_review(again.holds, review) == HoldDecision(again.holds)


def test_a_blocking_task_from_another_lens_or_review_starts_a_hold_of_its_own() -> None:
    security = replace(AGAIN, lens="security-reviewer")
    elsewhere = replace(BOTH, reviewed="batch-7")
    unchecked = (replace(HELD, batch=None),)
    assert decide_filing((HELD,), security, 3) == "held"
    assert decide_filing((HELD,), elsewhere, 3) == "held"
    assert decide_filing(unchecked, replace(AGAIN, reviewed=None), 3) == "held"


def test_a_blocking_task_filed_again_once_the_fixes_ran_out_asks_the_user_to_step_in() -> None:
    spent = replace(HELD, fixes=3)
    assert decide_filing((spent,), AGAIN, 3) == "stepped_in"
    assert decide_blocking(
        (spent,), AGAIN, FindingFix("12", "batch-1", "queued"), 3
    ) == HoldDecision((replace(spent, batch=None),), (word_finding_step_in(BUGS_REVIEWER, 3),))


def test_its_fixs_review_with_its_lens_completed_lifts_the_hold_with_its_notice() -> None:
    other = replace(HELD, lens="security-reviewer", title="Escape it", batch="batch-5")
    review = FixReview("batch-2", frozenset({BUGS_REVIEWER, "tests"}))
    decision = decide_fix_review((STRESS, HELD, other), review)
    assert decision == HoldDecision((STRESS, other), (word_finding_resumed(BUGS_REVIEWER),))


def test_its_fixs_review_without_its_lens_completed_leaves_the_hold_unchecked() -> None:
    decision = decide_fix_review((HELD, STRESS), FixReview("batch-2", frozenset({"tests"})))
    assert decision == HoldDecision(
        (replace(HELD, batch=None), STRESS), (word_unchecked(BUGS_REVIEWER),)
    )


def test_a_blocking_finding_its_merge_pass_didnt_decide_leaves_the_hold_unchecked() -> None:
    lens = frozenset({BUGS_REVIEWER})
    decision = decide_fix_review((HELD,), FixReview("batch-2", lens, lens, "incomplete"))
    assert decision == HoldDecision((replace(HELD, batch=None),), (word_unchecked(BUGS_REVIEWER),))


def test_a_blocking_finding_from_its_lens_decided_by_a_completed_merge_pass_lifts_it() -> None:
    lens = frozenset({BUGS_REVIEWER})
    decision = decide_fix_review((HELD,), FixReview("batch-2", lens, lens, "completed"))
    assert decision == HoldDecision((), (word_finding_resumed(BUGS_REVIEWER),))


def test_only_normal_findings_from_its_lens_lift_it_though_the_merge_pass_failed() -> None:
    review = FixReview("batch-2", frozenset({BUGS_REVIEWER}), frozenset({"security"}))
    decision = decide_fix_review((HELD,), review)
    assert decision == HoldDecision((), (word_finding_resumed(BUGS_REVIEWER),))


PROVEN = replace(HELD, proof="proven")

FIXED = FixedBy(BUGS_REVIEWER, "9", "F1")

HOLDING = replace(PROVEN, findings=("F1",))

NORMAL = FixedBy(BUGS_REVIEWER, "9", "F3")


def test_a_proven_blocking_task_filed_holds_merges_as_proven_for_its_findings() -> None:
    proven = replace(CRASH, filings=(LensFiling(BUGS_REVIEWER, "proven", ("F1",)),))
    decision = decide_blocking((), proven, FindingFix("9", "batch-2", "queued"), 3)
    assert decision == HoldDecision((HOLDING,), (word_finding_held(HOLDING, "queued"),))


def test_a_blocking_task_filed_again_takes_the_proof_and_findings_of_its_new_filing() -> None:
    proven = replace(AGAIN, filings=(LensFiling(BUGS_REVIEWER, "proven", ("F4",)),))
    decision = decide_blocking((HOLDING,), proven, FindingFix("12", "batch-4", "queued"), 3)
    again = replace(PROVEN, task="12", batch="batch-4", fixes=2, findings=("F4",))
    assert decision == HoldDecision((again,))


REFILED = BlockingTask(
    BUGS_REVIEWER,
    "c9",
    "Fix both",
    "batch-2",
    ("security-reviewer",),
    (
        LensFiling(BUGS_REVIEWER, "none", ("F7",)),
        LensFiling("security-reviewer", "proven", ("F8",)),
    ),
)


def test_a_refiled_hold_of_another_lens_takes_the_proof_and_findings_of_its_own_lens() -> None:
    security = replace(HOLDING, lens="security-reviewer")
    decision = decide_blocking((security,), REFILED, FindingFix("12", "batch-4", "queued"), 3)
    again = replace(security, task="12", batch="batch-4", fixes=2, findings=("F8",))
    assert decision == HoldDecision((again,))


def test_a_refiled_unproven_hold_of_another_lens_stays_unproven_beside_a_proven_first() -> None:
    filed = replace(
        REFILED,
        filings=(LensFiling(BUGS_REVIEWER, "proven", ("F7",)), LensFiling("security-reviewer")),
    )
    security = replace(HELD, lens="security-reviewer")
    decision = decide_blocking((security,), filed, FindingFix("12", "batch-4", "queued"), 3)
    assert decision == HoldDecision((replace(security, task="12", batch="batch-4", fixes=2),))


def test_a_new_hold_takes_the_proof_and_findings_of_the_first_lens() -> None:
    decision = decide_blocking((), REFILED, FindingFix("12", "batch-2", "queued"), 3)
    assert filter_finding_holds(decision.holds) == (
        FindingHold(BUGS_REVIEWER, "c9", "Fix both", "12", "batch-2", 1, "none", ("F7",)),
    )


def test_a_proven_hold_lifts_on_its_finding_verified_though_a_normal_one_is_reopened() -> None:
    review = FixReview(
        "batch-2", frozenset(), verified=frozenset({FIXED}), reopened=frozenset({NORMAL})
    )
    decision = decide_fix_review((HOLDING,), review)
    assert decision == HoldDecision((), (word_finding_resumed(BUGS_REVIEWER),))


def test_a_proven_hold_stays_when_only_a_normal_finding_of_its_fix_is_verified() -> None:
    lens = frozenset({BUGS_REVIEWER})
    review = FixReview("batch-2", lens, frozenset(), "completed", frozenset({NORMAL}))
    decision = decide_fix_review((HOLDING,), review)
    assert decision == HoldDecision(
        (replace(HOLDING, batch=None),), (word_unchecked(BUGS_REVIEWER),)
    )


def test_a_proven_hold_stays_until_every_finding_it_holds_is_verified() -> None:
    hold = replace(PROVEN, findings=("F1", "F2"))
    review = FixReview("batch-2", frozenset(), verified=frozenset({FIXED}))
    assert decide_fix_review((hold,), review).holds == (replace(hold, batch=None),)


def test_a_proven_hold_stays_when_its_finding_is_reopened_and_a_normal_one_verified() -> None:
    review = FixReview(
        "batch-2", frozenset(), verified=frozenset({NORMAL}), reopened=frozenset({FIXED})
    )
    assert decide_fix_review((HOLDING,), review).holds == (replace(HOLDING, batch=None),)


def test_a_proven_hold_saved_without_its_findings_lifts_on_any_verdict_of_its_fix() -> None:
    review = FixReview("batch-2", frozenset(), verified=frozenset({NORMAL}))
    assert decide_fix_review((PROVEN,), review).holds == ()


def test_a_proven_hold_its_lens_verified_lifts_with_its_notice() -> None:
    review = FixReview("batch-2", frozenset(), verified=frozenset({FIXED}))
    decision = decide_fix_review((STRESS, PROVEN), review)
    assert decision == HoldDecision((STRESS,), (word_finding_resumed(BUGS_REVIEWER),))


def test_a_proven_hold_its_lens_reopened_stays_unchecked_though_the_merge_pass_completed() -> None:
    lens = frozenset({BUGS_REVIEWER})
    review = FixReview("batch-2", lens, frozenset(), "completed", reopened=frozenset({FIXED}))
    decision = decide_fix_review((PROVEN,), review)
    assert decision == HoldDecision(
        (replace(PROVEN, batch=None),), (word_unchecked(BUGS_REVIEWER),)
    )


def test_a_proven_hold_with_one_finding_verified_and_another_reopened_stays() -> None:
    both = frozenset({FIXED})
    review = FixReview("batch-2", frozenset(), verified=both, reopened=both)
    assert decide_fix_review((PROVEN,), review).holds == (replace(PROVEN, batch=None),)


@pytest.mark.parametrize(
    "verified",
    [
        frozenset[FixedBy](),
        frozenset({FixedBy("tests-reviewer", "9", "F1")}),
        frozenset({FixedBy(BUGS_REVIEWER, "12", "F1")}),
    ],
)
def test_a_proven_hold_without_its_lens_verdict_on_its_fix_stays_unchecked(
    verified: frozenset[FixedBy],
) -> None:
    lens = frozenset({BUGS_REVIEWER})
    review = FixReview("batch-2", lens, frozenset(), "completed", verified)
    decision = decide_fix_review((PROVEN,), review)
    assert decision == HoldDecision(
        (replace(PROVEN, batch=None),), (word_unchecked(BUGS_REVIEWER),)
    )


def test_a_hold_proving_didnt_run_for_lifts_on_its_lens_completing_as_before() -> None:
    lens = frozenset({BUGS_REVIEWER})
    review = FixReview("batch-2", lens, reopened=frozenset({FIXED}))
    decision = decide_fix_review((HELD,), review)
    assert decision == HoldDecision((), (word_finding_resumed(BUGS_REVIEWER),))


def test_a_review_of_another_batch_changes_no_hold() -> None:
    review = FixReview("batch-3", frozenset({BUGS_REVIEWER}))
    assert decide_fix_review((HELD,), review) == HoldDecision((HELD,))


def test_its_fixs_batch_closing_unreviewed_leaves_the_hold_unchecked() -> None:
    assert decide_unreviewed((STRESS, HELD), (HELD,)) == HoldDecision(
        (STRESS, replace(HELD, batch=None)), (word_unchecked(BUGS_REVIEWER),)
    )


def test_a_fix_closed_by_its_proofs_lifts_only_the_holds_it_fixes() -> None:
    other = replace(HELD, lens="tests-reviewer", task="11")
    assert decide_proven_fix((STRESS, HELD, other), ("9", "4")) == HoldDecision(
        (STRESS, other), (word_finding_resumed(BUGS_REVIEWER),)
    )


def test_a_fix_closed_by_its_proofs_holding_nothing_changes_no_hold() -> None:
    assert decide_proven_fix((STRESS, HELD), ("4",)) == HoldDecision((STRESS, HELD))


def test_finding_holds_sit_beside_set_holds_and_a_sets_failure_leaves_them() -> None:
    decision = decide_failure((HELD,), Hold("soak", "c2", "Soak", "timed out"), 3, fixing=False)
    assert filter_finding_holds(decision.holds) == (HELD,)
    assert [hold.key for hold in filter_set_holds(decision.holds)] == ["soak"]
    assert find_hold((HELD,), BUGS_REVIEWER) is None


def test_a_finding_holds_key_stays_through_its_fixes() -> None:
    assert replace(HELD, task="12", batch="batch-4", fixes=2).key == HELD.key
    assert HELD.key != replace(HELD, title="Fix the leak").key


def test_restored_finding_holds_are_kept_whichever_sets_hold_merges() -> None:
    assert keep_holds((STRESS, HELD), set()) == (HELD,)


def test_finding_holds_read_drop_those_lifted_since_and_take_on_those_started() -> None:
    newer = replace(HELD, fixes=2)
    assert fold_holds((HELD,), set(), NONE_LIFTED, (newer,)) == (newer,)
    assert fold_holds((STRESS, HELD), {"stress"}, add_lift(NONE_LIFTED, HELD.key), ()) == (STRESS,)
    assert fold_holds((HELD,), set(), "every", ()) == ()


def test_a_finding_hold_shows_its_lens_commit_and_title() -> None:
    assert BLOCKING_REASON == "blocking finding"
    assert view_hold(HELD) == MergeHold(
        set=BUGS_REVIEWER,
        commit="1a2b3c4d5e",
        reason="blocking finding",
        finding="Fix the crash",
    )


UNCHECKED = replace(HELD, batch=None)


@pytest.mark.parametrize(
    ("holds", "tasks", "armed", "notes"),
    [
        ((STRESS, UNCHECKED), ("9",), (STRESS, replace(HELD, batch="batch-7")), 1),
        ((UNCHECKED,), ("12", "9"), (replace(HELD, batch="batch-7"),), 1),
        ((UNCHECKED,), ("12",), (UNCHECKED,), 0),
        ((HELD,), ("9",), (HELD,), 0),
        ((STRESS,), ("9",), (STRESS,), 0),
    ],
    ids=[
        "its own fix",
        "a fix carrying on from it",
        "another task",
        "already checked",
        "a set's hold",
    ],
)
def test_a_reopened_fix_arms_only_the_unchecked_finding_holds_it_fixes(
    holds: tuple[AnyHold, ...], tasks: tuple[str, ...], armed: tuple[AnyHold, ...], notes: int
) -> None:
    assert decide_reopened_fix(holds, tasks, "batch-7") == HoldDecision(
        armed, (word_finding_rechecked(BUGS_REVIEWER),) * notes
    )


def test_a_reopened_hold_lifts_on_its_new_batchs_clearing_review_alone() -> None:
    armed = decide_reopened_fix((UNCHECKED,), ("9",), "batch-7").holds
    lens = frozenset({BUGS_REVIEWER})
    assert decide_fix_review(armed, FixReview("batch-2", lens)) == HoldDecision(armed)
    assert decide_fix_review(armed, FixReview("batch-7", lens)) == HoldDecision(
        (), (word_finding_resumed(BUGS_REVIEWER),)
    )


def test_a_reopened_proven_hold_lifts_only_on_its_lens_verifying_its_own_fix() -> None:
    armed = decide_reopened_fix((replace(HOLDING, batch=None),), ("9",), "batch-7").holds
    elsewhere = FixedBy(BUGS_REVIEWER, "12", "F1")
    review = FixReview("batch-7", frozenset({BUGS_REVIEWER}), verified=frozenset({elsewhere}))
    assert decide_fix_review(armed, review) == HoldDecision(
        (replace(HOLDING, batch=None),), (word_unchecked(BUGS_REVIEWER),)
    )
    verified = FixReview("batch-7", frozenset(), verified=frozenset({FIXED}))
    assert decide_fix_review(armed, verified).holds == ()
