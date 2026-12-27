from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.merge_holds import BlockingTask, FixedBy, LensFiling
from orbit.agent.domain.merge_pass import (
    NO_FINDING_NAMED,
    NO_REASON,
    NOT_BLOCKING,
    UNPROVEN_BLOCKING,
    Dismissal,
    ReviewSuggestion,
    build_blocking_task,
    count_outcomes,
    end_task_in,
    find_proven_filings,
    list_judged_fixes,
    list_proven,
    list_undecided,
    mark_dismissed,
    mark_filed,
    mark_task_ended,
    read_dismissal,
    read_review_suggestion,
    refuse_decision,
    refuse_filing,
    refuse_severity,
    refuse_undecided,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    BatchReview,
    CommitReview,
    Finding,
    ReviewGroup,
    ReviewJob,
    with_task,
)
from orbit.protocol import TaskSpec

JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))


def finding(number: int) -> Finding:
    return Finding(f"F{number}", "bugs-reviewer", f"Issue {number}", "", "normal")


GROUP = ReviewGroup(
    JOB,
    lenses=("2", "3"),
    ended=("2", "3"),
    findings=(finding(1), finding(2), finding(3)),
    stage="merging",
    merges=("4",),
)


def outcomes(group: ReviewGroup) -> list[tuple[str, str, str | None, str | None]]:
    return [(f.id, f.outcome, f.task, f.reason) for f in group.findings]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"title": "Fix it", "prompt": "Now."}, ReviewSuggestion("Fix it", "Now.")),
        (
            {"title": "Fix it", "findings": ["F1", " F3", "F1"], "severity": "blocking"},
            ReviewSuggestion("Fix it", "", ("F1", "F3"), "blocking"),
        ),
        ({"title": "Fix it", "findings": None, "severity": None}, ReviewSuggestion("Fix it", "")),
        ({"title": "  "}, ArgumentsRefused("A task needs a title.")),
        (
            {"title": "Fix it", "findings": "F1"},
            ArgumentsRefused('A task\'s findings are a list of finding ids, such as ["F1", "F3"].'),
        ),
        (
            {"title": "Fix it", "findings": [1]},
            ArgumentsRefused('A task\'s findings are a list of finding ids, such as ["F1", "F3"].'),
        ),
        (
            {"title": "Fix it", "severity": "urgent"},
            ArgumentsRefused('A task\'s severity is "blocking" or "normal", not \'urgent\'.'),
        ),
    ],
)
def test_a_review_suggestion_is_read_from_its_arguments_or_refused(
    arguments: dict[str, Any], expected: ReviewSuggestion | ArgumentsRefused
) -> None:
    assert read_review_suggestion(arguments) == expected


def test_a_dismissal_takes_its_finding_and_reason() -> None:
    assert read_dismissal({"finding": " F2 ", "reason": " Covered. "}) == Dismissal(
        "F2", "Covered."
    )


def test_a_dismissal_without_a_reason_is_refused() -> None:
    assert read_dismissal({"finding": "F2", "reason": "  "}) == ArgumentsRefused(NO_REASON)


def test_filing_names_the_first_finding_filed_and_the_rest_merged_into_its_task() -> None:
    assert outcomes(mark_filed(GROUP, ("F3", "F1"), "7")) == [
        ("F1", "merged", "7", None),
        ("F2", "undecided", None, None),
        ("F3", "filed", "7", None),
    ]


def test_dismissing_records_the_reason() -> None:
    dismissed = mark_dismissed(GROUP, Dismissal("F2", "Covered."))
    assert outcomes(dismissed)[1] == ("F2", "dismissed", None, "Covered.")


def test_filing_must_name_a_finding() -> None:
    assert refuse_filing(GROUP, ()) == NO_FINDING_NAMED


def test_filing_refuses_the_first_finding_it_cant_decide() -> None:
    decided = mark_filed(GROUP, ("F1",), "7")
    assert refuse_filing(decided, ("F2", "F9", "F1")) == (
        "F9 isn't an undecided finding of this review."
    )
    assert refuse_filing(decided, ("F2", "F3")) is None


BLOCKING_GROUP = replace(
    GROUP,
    findings=(
        finding(1),
        replace(finding(2), role="security-reviewer", severity="blocking"),
        finding(3),
    ),
)


def test_filing_as_blocking_needs_a_blocking_finding_among_those_named() -> None:
    assert NOT_BLOCKING == "File as blocking only when a blocking finding is among findings."
    assert refuse_filing(BLOCKING_GROUP, ("F1", "F3"), "blocking") == NOT_BLOCKING
    assert refuse_filing(BLOCKING_GROUP, ("F1", "F2"), "blocking") is None
    assert refuse_filing(BLOCKING_GROUP, ("F1",), "normal") is None


def test_filing_as_blocking_with_no_finding_named_is_refused() -> None:
    assert refuse_severity((), "blocking") == NOT_BLOCKING
    assert refuse_severity((), "normal") is None


def test_a_blocking_task_names_the_lens_of_its_blocking_finding_named_first() -> None:
    batch_group = replace(
        BLOCKING_GROUP, job=replace(JOB, commits=("c1", "c2"), kind=BatchReview("batch-3"))
    )
    suggestion = ReviewSuggestion("Fix it", "", ("F2", "F1"), "blocking")
    assert build_blocking_task(batch_group, suggestion) == BlockingTask(
        "security-reviewer",
        "c2",
        "Fix it",
        "batch-3",
        filings=(LensFiling("security-reviewer", "none", ("F2",)),),
    )


def test_a_blocking_task_is_raised_by_the_lens_of_its_first_blocking_finding() -> None:
    group = replace(
        BLOCKING_GROUP,
        findings=(
            replace(finding(1), role="tests-reviewer"),
            replace(finding(2), severity="blocking"),
            replace(finding(3), role="security-reviewer", severity="blocking"),
        ),
    )
    suggestion = ReviewSuggestion("Fix it", "", ("F1", "F3", "F2"), "blocking")
    assert build_blocking_task(group, suggestion) == BlockingTask(
        "security-reviewer",
        "c1",
        "Fix it",
        None,
        ("bugs-reviewer",),
        (
            LensFiling("security-reviewer", "none", ("F3",)),
            LensFiling("bugs-reviewer", "none", ("F2",)),
        ),
    )


PROVEN_GROUP = replace(
    GROUP,
    findings=(
        replace(finding(1), severity="blocking", proof="proven", proof_note="It fails."),
        replace(finding(2), role="security-reviewer", severity="blocking", proof="unproven"),
        replace(finding(3), proof="not_applicable"),
        replace(finding(4), severity="blocking", proof="not_applicable"),
        replace(finding(5), severity="blocking", proof="pending"),
    ),
)


def test_filing_as_blocking_accepts_a_proven_blocking_finding() -> None:
    assert refuse_filing(PROVEN_GROUP, ("F2", "F1"), "blocking") is None


@pytest.mark.parametrize("named", [("F2",), ("F2", "F3"), ("F4",), ("F5",)])
def test_filing_as_blocking_refuses_blocking_findings_none_of_them_proven(
    named: tuple[str, ...],
) -> None:
    assert UNPROVEN_BLOCKING == (
        "File as blocking only when a proven blocking finding is among findings; file an"
        " unproven one as normal or dismiss it."
    )
    assert refuse_filing(PROVEN_GROUP, named, "blocking") == UNPROVEN_BLOCKING


def test_filing_as_blocking_naming_only_normal_findings_is_still_not_blocking() -> None:
    assert refuse_filing(PROVEN_GROUP, ("F3",), "blocking") == NOT_BLOCKING


def test_filing_an_unproven_blocking_finding_as_normal_is_accepted() -> None:
    assert refuse_filing(PROVEN_GROUP, ("F2",), "normal") is None


def test_a_blocking_task_is_held_only_for_the_lenses_of_its_proven_blocking_findings() -> None:
    suggestion = ReviewSuggestion("Fix it", "", ("F2", "F1", "F4", "F5"), "blocking")
    assert build_blocking_task(PROVEN_GROUP, suggestion) == BlockingTask(
        "bugs-reviewer",
        "c1",
        "Fix it",
        None,
        filings=(LensFiling("bugs-reviewer", "proven", ("F1",)),),
    )


def test_a_blocking_task_is_proven_only_by_a_proven_finding_of_its_own_lens() -> None:
    group = replace(
        PROVEN_GROUP,
        findings=(
            *PROVEN_GROUP.findings,
            replace(finding(6), role="security-reviewer", severity="blocking"),
        ),
    )
    suggestion = ReviewSuggestion("Fix it", "", ("F6", "F1"), "blocking")
    assert build_blocking_task(group, suggestion) == BlockingTask(
        "security-reviewer",
        "c1",
        "Fix it",
        None,
        ("bugs-reviewer",),
        (
            LensFiling("security-reviewer", "none", ("F6",)),
            LensFiling("bugs-reviewer", "proven", ("F1",)),
        ),
    )


def test_a_blocking_task_holds_every_blocking_finding_of_its_lens_in_the_order_named() -> None:
    group = replace(
        GROUP,
        findings=(
            finding(1),
            replace(finding(2), severity="blocking"),
            replace(finding(3), severity="blocking", proof="proven"),
            replace(finding(4), role="security-reviewer", severity="blocking"),
        ),
    )
    suggestion = ReviewSuggestion("Fix it", "", ("F3", "F4", "F2", "F1"), "blocking")
    assert build_blocking_task(group, suggestion) == BlockingTask(
        "bugs-reviewer",
        "c1",
        "Fix it",
        None,
        ("security-reviewer",),
        (
            LensFiling("bugs-reviewer", "proven", ("F3", "F2")),
            LensFiling("security-reviewer", "none", ("F4",)),
        ),
    )


def test_the_lens_and_fix_of_each_finding_given_an_outcome_are_listed() -> None:
    verified = replace(finding(1), outcome="verified", task="7")
    reopened = replace(finding(2), role="tests-reviewer", outcome="reopened", task="8")
    unfiled = replace(finding(3), outcome="verified")
    groups = (replace(GROUP, findings=(verified, reopened)), replace(GROUP, findings=(unfiled,)))
    assert list_judged_fixes(groups, "verified") == {FixedBy("bugs-reviewer", "7", "F1")}
    assert list_judged_fixes(groups, "reopened") == {FixedBy("tests-reviewer", "8", "F2")}


def test_a_blocking_task_of_unproven_blocking_findings_only_is_no_blocking_task() -> None:
    suggestion = ReviewSuggestion("Fix it", "", ("F2",), "blocking")
    assert build_blocking_task(PROVEN_GROUP, suggestion) is None


@pytest.mark.parametrize(
    "suggestion",
    [
        ReviewSuggestion("Fix it", "", ("F2",), "normal"),
        ReviewSuggestion("Fix it", "", (), "blocking"),
        ReviewSuggestion("Fix it", "", ("F9",), "blocking"),
        ReviewSuggestion("Fix it", "", ("F1", "F3"), "blocking"),
    ],
)
def test_a_normal_task_or_one_naming_no_blocking_finding_known_is_no_blocking_task(
    suggestion: ReviewSuggestion,
) -> None:
    assert build_blocking_task(BLOCKING_GROUP, suggestion) is None


@pytest.mark.parametrize(
    ("group", "expected"),
    [
        (mark_filed(GROUP, ("F1",), "7"), "F1 is already filed."),
        (mark_filed(GROUP, ("F3", "F1"), "7"), "F1 is already merged."),
        (mark_task_ended(mark_filed(GROUP, ("F1",), "7"), ("7",), "fixed"), "F1 is already fixed."),
        (
            mark_task_ended(mark_filed(GROUP, ("F1",), "7"), ("7",), "given_up"),
            "F1 is already given up.",
        ),
    ],
)
def test_a_finding_decided_once_isnt_decided_again(group: ReviewGroup, expected: str) -> None:
    assert refuse_decision(group, "F1") == expected


def test_completion_waits_for_every_finding() -> None:
    assert list_undecided(GROUP) == ("F1", "F2", "F3")
    filed = mark_filed(GROUP, ("F1", "F3"), "7")
    assert refuse_undecided(filed) == (
        "Decide every finding first: F2 has no outcome. File them with suggest_task or dismiss"
        " them with dismiss_finding."
    )
    assert refuse_undecided(mark_dismissed(filed, Dismissal("F2", "Covered."))) is None


def test_a_merge_pass_ending_leaves_its_undecided_findings_unanswered() -> None:
    ended = end_task_in(mark_filed(GROUP, ("F1",), "7"), "4")
    assert [f.outcome for f in ended.findings] == ["filed", "unanswered", "unanswered"]
    assert count_outcomes(ended) == {"filed": 1, "merged": 0, "dismissed": 0, "unanswered": 2}


def test_findings_wait_for_the_last_of_several_merge_passes() -> None:
    two = ReviewGroup(JOB, findings=GROUP.findings, stage="merging", merges=("4", "5"))
    first = end_task_in(two, "4")
    assert list_undecided(first) == ("F1", "F2", "F3")
    assert list_undecided(end_task_in(first, "5")) == ()


def test_a_lens_ending_decides_nothing() -> None:
    reviewing = ReviewGroup(JOB, lenses=("2",), findings=GROUP.findings)
    assert end_task_in(reviewing, "2").findings == GROUP.findings


def test_a_task_ending_marks_only_the_findings_filed_in_it() -> None:
    filed = mark_filed(mark_filed(GROUP, ("F1", "F2"), "7"), ("F3",), "8")
    fixed = mark_task_ended(filed, ("7", "9"), "fixed")
    assert [f.outcome for f in fixed.findings] == ["fixed", "fixed", "filed"]


def test_a_task_ending_with_a_reason_gives_it_only_the_findings_filed_in_it() -> None:
    filed = mark_filed(mark_filed(GROUP, ("F1",), "7"), ("F3",), "8")
    fixed = mark_task_ended(filed, ("7",), "fixed", "Already fixed.")
    assert [(f.outcome, f.reason) for f in fixed.findings] == [
        ("fixed", "Already fixed."),
        ("undecided", None),
        ("filed", None),
    ]


def test_a_task_ending_without_a_reason_keeps_each_findings_own() -> None:
    filed = mark_filed(GROUP, ("F1",), "7")
    reasoned = replace(filed, findings=(replace(filed.findings[0], reason="Kept."),))
    fixed = mark_task_ended(reasoned, ("7",), "fixed")
    assert [(f.outcome, f.reason) for f in fixed.findings] == [("fixed", "Kept.")]


def test_only_a_task_booked_after_the_fan_in_is_a_merge_pass() -> None:
    reviewing = ReviewGroup(JOB, lenses=("2",))
    assert with_task(reviewing, "4") == reviewing
    assert with_task(GROUP, "5").merges == ("4", "5")
    assert with_task(GROUP, "4").merges == ("4",)


def test_a_task_lists_itself_and_the_tasks_it_fixes_on_the_board() -> None:
    board = TaskBoard()
    first = board.add(TaskSpec(prompt="Fix it."))
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=first)
    again = board.add(TaskSpec(prompt="Fix it."), fixes=fix)
    assert board.list_fixed(board.get(again)) == (again, fix, first)
    assert board.list_fixed(board.get(first)) == (first,)


def test_proven_filings_are_the_proven_filed_and_merged_findings_by_their_task() -> None:
    proven = replace(finding(1), proof="proven")
    group = replace(
        GROUP,
        findings=(
            replace(proven, outcome="filed", task="5"),
            replace(proven, id="F2", outcome="merged", task="5"),
            replace(proven, id="F3", outcome="filed", task="6"),
            replace(proven, id="F4", proof="unproven", outcome="filed", task="6"),
            replace(proven, id="F5", outcome="fixed", task="7"),
            replace(proven, id="F6"),
            replace(proven, id="F7", outcome="filed"),
        ),
    )

    assert find_proven_filings(group) == {"5": ("F1", "F2"), "6": ("F3",)}


PROVING_GROUP = replace(
    GROUP,
    findings=(
        replace(finding(1), proof="proven"),
        replace(finding(2), proof="unproven"),
        replace(finding(3), proof="pending"),
        replace(finding(4), proof="proven"),
        finding(5),
    ),
)


@pytest.mark.parametrize(
    ("named", "expected"),
    [
        (("F1", "F2", "F3", "F4", "F5"), ("F1", "F4")),
        (("F4", "F1"), ("F1", "F4")),
        (("F2", "F3", "F5"), ()),
        (("F4", "F9"), ("F4",)),
        ((), ()),
    ],
)
def test_the_proven_findings_listed_are_those_named_and_proven_in_group_order(
    named: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    assert list_proven(PROVING_GROUP, named) == expected
