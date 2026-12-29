from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    BLOCKING_REFUSED,
    MAX_MESSAGES_CHARACTERS,
    BatchReview,
    CommitReview,
    Finding,
    FindingReport,
    KnowledgeReview,
    MergeBriefing,
    OwnReview,
    ReviewGroup,
    ReviewJob,
    SetReview,
    Severity,
    SuperReview,
    cap_report,
    cap_set_severity,
    fan_in_due,
    fan_in_due_again,
    find_review_background,
    finding_refusal,
    finished_fields,
    finished_values,
    list_findings_by_task,
    quotes_messages,
    read_finding_report,
    review_over,
    set_review,
    show_finding,
    with_ended,
    with_finding,
    with_lens,
)
from orbit.agent.domain.roles import Role
from orbit.agent.domain.verification import BackgroundSwitch, CheckSet
from orbit.protocol import (
    FINDING_KINDS,
    MISSED_USER_KIND,
    REVIEW_ORIGIN,
    SUPER_REVIEW,
    UNHANDLED_FAILURE_KIND,
    WEAK_TEST_KIND,
    FindingState,
)

COMMIT = ReviewJob(commits=("1a2b3c4d",), round=0, kind=CommitReview(reviewed=("1",)))
BATCH = ReviewJob(commits=("c1", "c2", "9f8e7d6c"), round=1, kind=BatchReview("batch-2"))
SUPER = ReviewJob(commits=("5e6f7a8b9",), round=0, kind=SuperReview())
KNOWLEDGE = ReviewJob(commits=("5e6f7a8b9",), round=0, kind=KnowledgeReview())
LESSONS = ReviewJob(commits=("5e6f7a8b9",), round=0, kind=OwnReview("lessons"))
SET = set_review("mutation", "1a2b3c4d")

LENS = Role(instructions="Look.", verify=False)
BLOCKER = LENS.model_copy(update={"blocking_findings": True})

NORMAL = FindingReport("Off by one", "parse() stops early.", "normal", WEAK_TEST_KIND)
BLOCKING = FindingReport(
    "Crash on empty input", "parse('') raises.", "blocking", UNHANDLED_FAILURE_KIND
)
BUCKET = FindingReport(
    "Bucket refills backwards", "refill() subtracts.", "blocking", MISSED_USER_KIND
)

KINDS_REFUSAL = (
    "A finding's kind is one of unhandled_failure, untested_wiring, misplaced_rule, missed_user,"
    " stale_docs, weak_test, duplicate_rule, unchecked_input or other, not {kind!r}."
)


def reported(group: ReviewGroup, reporter: str, *reports: FindingReport) -> ReviewGroup:
    for report in reports:
        group, _ = with_finding(group, reporter, report, "2")
    return group


def test_a_reported_finding_has_its_title_on_one_line_and_its_body_stripped() -> None:
    arguments = {
        "title": "  Off\n by   one ",
        "body": "\nparse() stops early.\n",
        "severity": "normal",
        "kind": "weak_test",
    }
    assert read_finding_report(arguments) == FindingReport(
        "Off by one", "parse() stops early.", "normal", WEAK_TEST_KIND
    )


def test_a_reported_finding_without_a_body_has_an_empty_one() -> None:
    report = read_finding_report({"title": "Off by one", "severity": "blocking", "kind": "other"})
    assert report == FindingReport("Off by one", "", "blocking", "other")


@pytest.mark.parametrize("kind", FINDING_KINDS)
def test_a_reported_finding_of_each_known_kind_is_read_with_that_kind(kind: str) -> None:
    report = read_finding_report({"title": "Off by one", "severity": "normal", "kind": kind})
    assert report == FindingReport("Off by one", "", "normal", kind)


@pytest.mark.parametrize("kind", ["bug", "", None, 3, "Missed_User"], ids=repr)
def test_a_reported_finding_of_an_unknown_or_missing_kind_is_refused_listing_the_kinds(
    kind: object,
) -> None:
    arguments = {"title": "Off by one", "severity": "normal", "kind": kind}
    assert read_finding_report(arguments) == ArgumentsRefused(KINDS_REFUSAL.format(kind=kind))


def test_a_reported_finding_without_a_kind_is_refused_naming_none() -> None:
    report = read_finding_report({"title": "Off by one", "severity": "normal"})
    assert report == ArgumentsRefused(KINDS_REFUSAL.format(kind=None))


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        ({"title": " ", "body": "x", "severity": "normal"}, "A finding needs a title."),
        (
            {"title": "Off by one", "severity": "urgent"},
            'A finding\'s severity is "blocking" or "normal", not \'urgent\'.',
        ),
        (
            {"title": "Off by one"},
            'A finding\'s severity is "blocking" or "normal", not None.',
        ),
    ],
)
def test_a_reported_finding_is_refused_without_a_title_or_a_known_severity(
    arguments: dict[str, Any], refusal: str
) -> None:
    assert read_finding_report(arguments) == ArgumentsRefused(refusal)


def test_a_blocking_finding_from_a_role_without_blocking_findings_is_refused() -> None:
    assert finding_refusal(ReviewGroup(COMMIT), "tests-reviewer", LENS, BLOCKING, 10) == (
        BLOCKING_REFUSED
    )
    assert BLOCKING_REFUSED == (
        "Only a role with blocking_findings = true may report a blocking finding; report it as"
        " normal."
    )


def test_a_blocking_finding_from_a_role_with_blocking_findings_is_taken() -> None:
    assert finding_refusal(ReviewGroup(COMMIT), "bugs-reviewer", BLOCKER, BLOCKING, 10) is None


def test_a_normal_finding_from_any_role_is_taken() -> None:
    assert finding_refusal(ReviewGroup(COMMIT), "tests-reviewer", LENS, NORMAL, 10) is None


@pytest.mark.parametrize(
    ("severity", "background", "capped"),
    [
        ("blocking", "on", "normal"),
        ("blocking", "off", "normal"),
        ("blocking", "none", "blocking"),
        ("normal", "on", "normal"),
        ("normal", "off", "normal"),
        ("normal", "none", "normal"),
    ],
)
def test_a_background_sets_findings_are_capped_at_normal_and_others_kept(
    severity: Severity, background: BackgroundSwitch, capped: Severity
) -> None:
    assert cap_set_severity(severity, background) == capped


FUZZ = CheckSet("fuzz", (), background="off")
BENCH = CheckSet("bench", ())


@pytest.mark.parametrize(
    ("job", "background"),
    [
        (set_review("fuzz", "c1"), "off"),
        (set_review("bench", "c1"), "none"),
        (set_review("gone", "c1"), "none"),
        (COMMIT, "none"),
        (BATCH, "none"),
    ],
)
def test_a_reviews_background_is_its_sets_and_none_for_any_other_review(
    job: ReviewJob, background: BackgroundSwitch
) -> None:
    assert find_review_background(job.kind, (FUZZ, BENCH)) == background


def test_a_blocking_report_on_a_background_sets_review_is_lowered_to_normal() -> None:
    assert cap_report(BLOCKING, set_review("fuzz", "c1"), (FUZZ, BENCH)) == replace(
        BLOCKING, severity="normal"
    )


@pytest.mark.parametrize("job", [set_review("bench", "c1"), COMMIT])
def test_a_blocking_report_on_any_other_review_stays_blocking(job: ReviewJob) -> None:
    assert cap_report(BLOCKING, job, (FUZZ, BENCH)) == BLOCKING


def test_a_finding_past_the_limit_from_one_lens_is_refused() -> None:
    group = reported(ReviewGroup(COMMIT), "bugs-reviewer", *[NORMAL] * 10)
    assert finding_refusal(group, "bugs-reviewer", LENS, NORMAL, 10) == (
        "This review has already reported 10 findings, the most allowed."
    )


def test_another_lenses_findings_dont_count_toward_a_lenses_limit() -> None:
    group = reported(ReviewGroup(COMMIT), "bugs-reviewer", *[NORMAL] * 2)
    assert finding_refusal(group, "tests-reviewer", LENS, NORMAL, 2) is None


def test_findings_are_numbered_within_their_review_in_the_order_reported() -> None:
    group, first = with_finding(ReviewGroup(COMMIT), "bugs-reviewer", BLOCKING, "2")
    group, second = with_finding(group, "tests-reviewer", NORMAL, "3")
    assert first == Finding(
        "F1",
        "bugs-reviewer",
        "Crash on empty input",
        "parse('') raises.",
        "blocking",
        reported_in="2",
        kind=UNHANDLED_FAILURE_KIND,
    )
    assert (second.id, second.role, second.outcome, second.task, second.reason) == (
        "F2",
        "tests-reviewer",
        "undecided",
        None,
        None,
    )
    assert group.findings == (first, second)


def test_findings_are_listed_on_the_review_task_that_reported_each_without_their_body() -> None:
    group, _ = with_finding(ReviewGroup(COMMIT), "security-reviewer", BUCKET, "2")
    group, _ = with_finding(group, "tests-reviewer", NORMAL, "3")
    group, _ = with_finding(group, "security-reviewer", NORMAL, "2")
    assert list_findings_by_task(group) == {
        "2": (
            FindingState(
                id="F1",
                title="Bucket refills backwards",
                lens="security-reviewer",
                blocking=True,
                kind=MISSED_USER_KIND,
            ),
            FindingState(id="F3", title="Off by one", lens="security-reviewer", kind="weak_test"),
        ),
        "3": (FindingState(id="F2", title="Off by one", lens="tests-reviewer", kind="weak_test"),),
    }


def test_a_listed_finding_carries_its_outcome_the_task_filed_for_it_and_its_reason() -> None:
    filed = Finding("F1", "bugs-reviewer", "Crash", "", "normal", "filed", "14", None, "2")
    dismissed = replace(filed, id="F2", outcome="dismissed", task=None, reason="Not worth it.")
    states = list_findings_by_task(replace(ReviewGroup(COMMIT), findings=(filed, dismissed)))
    assert [(s.outcome, s.task, s.reason) for s in states["2"]] == [
        ("filed", "14", None),
        ("dismissed", None, "Not worth it."),
    ]


def test_a_finding_saved_before_kinds_were_kept_shows_no_kind() -> None:
    old = Finding("F1", "bugs-reviewer", "Crash", "", "normal", reported_in="2")
    states = list_findings_by_task(replace(ReviewGroup(COMMIT), findings=(old,)))
    assert states["2"][0].kind is None


def test_a_shown_finding_carries_its_proof_state() -> None:
    unproven = Finding("F1", "bugs-reviewer", "Crash", "", "normal", proof="unproven")
    assert show_finding(unproven).proof == "unproven"


def test_a_shown_finding_proving_didnt_run_for_serialises_without_a_proof() -> None:
    shown = show_finding(Finding("F1", "bugs-reviewer", "Crash", "", "normal"))
    assert "proof" not in shown.model_dump()


def test_findings_reported_before_orbit_kept_their_task_are_listed_on_none() -> None:
    old = Finding("F1", "bugs-reviewer", "Crash", "", "normal")
    assert list_findings_by_task(replace(ReviewGroup(COMMIT), findings=(old,))) == {}


def test_a_review_whose_lenses_have_all_ended_is_due_to_fan_in() -> None:
    group = with_ended(with_ended(with_lens(with_lens(ReviewGroup(COMMIT), "2"), "3"), "3"), "2")
    assert fan_in_due(group)


def test_a_review_with_a_lens_still_reviewing_isnt_due_to_fan_in() -> None:
    group = with_ended(with_lens(with_lens(ReviewGroup(COMMIT), "2"), "3"), "3")
    assert not fan_in_due(group)


def test_a_review_without_lenses_never_fans_in() -> None:
    assert not fan_in_due(with_ended(ReviewGroup(COMMIT), "2"))


def test_a_review_fans_in_once() -> None:
    group = ReviewGroup(COMMIT, lenses=("2",), ended=("2",), stage="merging")
    assert not fan_in_due(group)


FOUND = Finding("F1", "bugs", "Crash on empty input", "parse('') raises.", "blocking")


def test_a_review_saved_merging_with_findings_and_no_merge_pass_is_due_to_fan_in_again() -> None:
    group = ReviewGroup(COMMIT, lenses=("2",), ended=("2",), findings=(FOUND,), stage="merging")
    assert fan_in_due_again(group)


def test_a_review_still_reviewing_isnt_due_to_fan_in_again() -> None:
    group = ReviewGroup(COMMIT, lenses=("2",), ended=("2",), findings=(FOUND,))
    assert not fan_in_due_again(group)


def test_a_review_merging_with_no_findings_isnt_due_to_fan_in_again() -> None:
    group = ReviewGroup(COMMIT, lenses=("2",), ended=("2",), stage="merging")
    assert not fan_in_due_again(group)


def test_a_review_whose_merge_pass_was_booked_isnt_due_to_fan_in_again() -> None:
    group = ReviewGroup(
        COMMIT, lenses=("2",), ended=("2",), findings=(FOUND,), stage="merging", merges=("3",)
    )
    assert not fan_in_due_again(group)


def test_a_task_ended_or_booked_twice_is_kept_once_in_order() -> None:
    group = with_lens(with_lens(with_lens(ReviewGroup(COMMIT), "3"), "2"), "3")
    assert with_ended(with_ended(group, "2"), "2").ended == ("2",)
    assert group.lenses == ("3", "2")


def test_a_review_without_lenses_is_over_once_its_tasks_have_ended() -> None:
    group = with_ended(ReviewGroup(COMMIT), "2")
    assert not review_over(group, ("2", "3"))
    assert review_over(with_ended(group, "3"), ("2", "3"))


def test_a_review_with_lenses_is_over_only_once_it_fanned_in_and_its_tasks_ended() -> None:
    ended = ReviewGroup(COMMIT, lenses=("2",), ended=("2",))
    assert not review_over(ended, ("2",))
    merging = ReviewGroup(COMMIT, lenses=("2",), ended=("2",), stage="merging")
    assert review_over(merging, ("2",))
    assert not review_over(merging, ("2", "4"))


@pytest.mark.parametrize(
    ("job", "review"),
    [
        (COMMIT, "commit"),
        (BATCH, "batch"),
        (SUPER, "super"),
        (KNOWLEDGE, "super"),
        (LESSONS, "super"),
        (SET, "set"),
    ],
)
def test_reviews_finished_says_what_the_review_reviewed(job: ReviewJob, review: str) -> None:
    assert finished_fields(job, ())["review"] == review


def test_a_sets_report_is_reviewed_at_round_0_of_its_one_commit_reviewing_no_task() -> None:
    assert ReviewJob(commits=("1a2b3c4d",), round=0, kind=SetReview("mutation")) == SET


def test_reviews_finished_says_whether_there_were_findings() -> None:
    finding = Finding("F1", "bugs-reviewer", "Off by one", "", "normal")
    assert finished_fields(COMMIT, ())["findings"] == "none"
    assert finished_fields(COMMIT, (finding,))["findings"] == "some"


@pytest.mark.parametrize(
    ("job", "title", "commit"),
    [
        (COMMIT, "Merge the findings of the review of commit 1a2b3c4", "1a2b3c4"),
        (
            BATCH,
            "Merge the findings of the review of the 3 commits made for review batch-2",
            "9f8e7d6",
        ),
        (SUPER, "Merge the findings of the super review at 5e6f7a8", "5e6f7a8"),
        (KNOWLEDGE, "Merge the findings of the super review at 5e6f7a8", "5e6f7a8"),
        (LESSONS, "Merge the findings of the super review at 5e6f7a8", "5e6f7a8"),
        (SET, "Merge the findings of the mutation report at 1a2b3c4", "1a2b3c4"),
    ],
)
def test_reviews_finished_titles_the_merge_by_what_was_reviewed(
    job: ReviewJob, title: str, commit: str
) -> None:
    values = finished_values(job, (), 5, MergeBriefing())
    assert (values["title"], values["commit"]) == (title, commit)


def test_reviews_finished_lists_each_finding_as_a_paragraph_in_id_order() -> None:
    group = reported(ReviewGroup(COMMIT), "bugs-reviewer", BLOCKING)
    group = reported(
        group, "tests-reviewer", FindingReport("No test for it", "", "normal", WEAK_TEST_KIND)
    )
    assert finished_values(COMMIT, group.findings, 5, MergeBriefing())["findings"] == (
        "F1 · bugs-reviewer · blocking: Crash on empty input\nparse('') raises.\n\n"
        "F2 · tests-reviewer · normal: No test for it"
    )


def test_reviews_finished_shows_each_findings_proof_state_after_its_heading() -> None:
    group = reported(ReviewGroup(COMMIT), "bugs-reviewer", BLOCKING)
    first = group.findings[0]
    findings = (
        replace(first, proof="proven", proof_note="The test fails: IndexError."),
        replace(first, id="F2", proof="unproven", proof_note="No prover was queued for it."),
        replace(first, id="F3", proof="not_applicable"),
        replace(first, id="F4"),
        replace(first, id="F5", proof="pending"),
    )
    heading = "· bugs-reviewer · blocking: Crash on empty input"
    assert finished_values(COMMIT, findings, 5, MergeBriefing())["findings"] == (
        f"F1 {heading}\nProof: proven.\nThe test fails: IndexError.\nparse('') raises.\n\n"
        f"F2 {heading}\nProof: unproven.\nNo prover was queued for it.\nparse('') raises.\n\n"
        f"F3 {heading}\nProof: not applicable (this lens's findings, or this kind, aren't"
        " proved).\nparse('') raises.\n\n"
        f"F4 {heading}\nparse('') raises.\n\n"
        f"F5 {heading}\nparse('') raises."
    )


def test_reviews_finished_shows_a_proof_state_without_a_note_or_body_alone() -> None:
    finding = Finding("F1", "bugs-reviewer", "Crash", "", "blocking", proof="proven")
    assert finished_values(COMMIT, (finding,), 5, MergeBriefing())["findings"] == (
        "F1 · bugs-reviewer · blocking: Crash\nProof: proven."
    )


def test_reviews_finished_gives_the_cap_and_lists_as_the_review_templates_do() -> None:
    values = finished_values(COMMIT, (), 7, MergeBriefing(("Add tests",), ("Add B",)))
    assert values == {
        "title": "Merge the findings of the review of commit 1a2b3c4",
        "commit": "1a2b3c4",
        "findings": "",
        "cap": "7",
        "queued": "Tasks already queued (don't suggest these):\n- Add tests",
        "landed_since": "Landed since (check your findings against these):\n- Add B",
        "messages": "",
    }


def test_reviews_finished_gives_empty_lists_when_nothing_is_queued_or_landed() -> None:
    values = finished_values(SUPER, (), 10, MergeBriefing())
    assert (values["queued"], values["landed_since"]) == ("", "")


def test_reviews_finished_quotes_a_reviewed_commits_message_indented_under_its_commit() -> None:
    briefing = MergeBriefing(messages=("Add the flag\n\nOrbit task:\n\nPlan: docs/x.md",))
    assert finished_values(COMMIT, (), 5, briefing)["messages"] == (
        "Reviewed commit 1a2b3c4:\n    Add the flag\n\n    Orbit task:\n\n    Plan: docs/x.md"
    )


def test_reviews_finished_quotes_each_of_a_batchs_messages_in_commit_order() -> None:
    briefing = MergeBriefing(messages=("Add a", "Add b", "Add c"))
    assert finished_values(BATCH, (), 5, briefing)["messages"] == (
        "Reviewed commit c1:\n    Add a\n\n"
        "Reviewed commit c2:\n    Add b\n\n"
        "Reviewed commit 9f8e7d6:\n    Add c"
    )


def test_reviews_finished_trims_the_messages_past_their_limit_to_the_limit_mark_included() -> None:
    briefing = MergeBriefing(messages=("x" * MAX_MESSAGES_CHARACTERS,))
    messages = finished_values(COMMIT, (), 5, briefing)["messages"]
    assert len(messages) == MAX_MESSAGES_CHARACTERS
    assert messages.endswith("x\n… (messages trimmed)")


_QUOTE_HEAD = "Reviewed commit 1a2b3c4:\n    "
_MESSAGES_MARK = "\n… (messages trimmed)"


def test_reviews_finished_quotes_messages_that_fit_their_limit_whole() -> None:
    briefing = MergeBriefing(messages=("x" * (MAX_MESSAGES_CHARACTERS - len(_QUOTE_HEAD)),))
    messages = finished_values(COMMIT, (), 5, briefing)["messages"]
    assert messages == _QUOTE_HEAD + "x" * (MAX_MESSAGES_CHARACTERS - len(_QUOTE_HEAD))


def test_reviews_finished_trims_messages_one_past_their_limit_with_the_mark_inside() -> None:
    briefing = MergeBriefing(messages=("x" * (MAX_MESSAGES_CHARACTERS - len(_QUOTE_HEAD) + 1),))
    messages = finished_values(COMMIT, (), 5, briefing)["messages"]
    assert messages == (
        _QUOTE_HEAD
        + "x" * (MAX_MESSAGES_CHARACTERS - len(_QUOTE_HEAD) - len(_MESSAGES_MARK))
        + _MESSAGES_MARK
    )


@pytest.mark.parametrize("job", [SUPER, KNOWLEDGE, LESSONS, SET])
def test_reviews_finished_quotes_no_messages_for_a_review_of_no_task(job: ReviewJob) -> None:
    briefing = MergeBriefing(messages=("Add it",))
    assert finished_values(job, (), 5, briefing)["messages"] == ""


@pytest.mark.parametrize(
    ("job", "quoted"),
    [
        (COMMIT, True),
        (BATCH, True),
        (SUPER, False),
        (KNOWLEDGE, False),
        (LESSONS, False),
        (SET, False),
    ],
)
def test_only_a_review_of_tasks_commits_quotes_their_messages(job: ReviewJob, quoted: bool) -> None:
    assert quotes_messages(job) is quoted


@pytest.mark.parametrize(
    ("job", "origin"),
    [
        (COMMIT, REVIEW_ORIGIN),
        (BATCH, REVIEW_ORIGIN),
        (SUPER, SUPER_REVIEW),
        (KNOWLEDGE, SUPER_REVIEW),
        (SET, REVIEW_ORIGIN),
    ],
)
def test_a_reviews_tasks_come_from_a_super_review_only_for_a_whole_codebase_review(
    job: ReviewJob, origin: str
) -> None:
    assert job.origin == origin


@pytest.mark.parametrize(
    ("job", "batch", "reviewed", "missing"),
    [
        (COMMIT, None, ("1",), ()),
        (ReviewJob(("c1",), 1, BatchReview("batch-2", ("3",), ("4",))), "batch-2", ("3",), ("4",)),
        (SUPER, None, (), ()),
        (KNOWLEDGE, None, (), ()),
        (SET, None, (), ()),
    ],
)
def test_only_a_batch_review_has_a_batch_and_tasks_missing_and_a_super_review_no_tasks(
    job: ReviewJob, batch: str | None, reviewed: tuple[str, ...], missing: tuple[str, ...]
) -> None:
    assert (job.batch, job.reviewed, job.missing) == (batch, reviewed, missing)
