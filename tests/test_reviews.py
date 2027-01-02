from collections.abc import Callable, Sequence
from dataclasses import replace

import pytest

from orbit.agent.domain.knowledge import Concept
from orbit.agent.domain.review_sample import Choose
from orbit.agent.domain.reviews import (
    MAX_ACCEPTED_TITLES,
    MAX_DIFF_CHARACTERS,
    MAX_FILES,
    MAX_LANDED,
    MAX_PENDING,
    VERDICT_CHECK_REFUSED,
    BatchReview,
    BatchSnapshot,
    CommitReview,
    Concern,
    Finding,
    FindingOutcome,
    JobKind,
    KnowledgeCount,
    KnowledgeReview,
    LandedSince,
    LaneSnapshot,
    NamedWholeKind,
    OwnReview,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
    ReviewLimits,
    ReviewPlanner,
    ReviewScope,
    SetReview,
    SuperReview,
    SuperReviewCount,
    WholeKind,
    find_finished_bookings,
    find_round_scope,
    kept_bookings,
    kept_groups,
    move_commit_review,
    move_review_values,
    narrow_lenses,
    pause_notice,
    pending_titles,
    quote_diff,
    raised_roles,
    refuse_report_in,
    review_skills,
    review_values,
    runnable_tasks,
    set_review,
    tell_landed_since,
    word_concerns,
)
from orbit.protocol import (
    LOGIC_REVIEWER,
    REVIEW_ORIGIN,
    REVIEWER,
    STYLE_REVIEWER,
    SUPER_REVIEW,
    TaskSpec,
    TaskState,
    TaskStatus,
)


def state(
    task_id: str,
    status: TaskStatus = "completed",
    origin: str = "manual",
    batch: str | None = None,
    prompt: str = "x",
) -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt=prompt),
        status=status,
        origin=origin,
        batch=batch,
    )


def planner(rounds: int = 3, cap: int = 5) -> ReviewPlanner:
    return ReviewPlanner(ReviewLimits(rounds=rounds, suggestions=cap))


def test_a_commit_from_the_users_task_is_reviewed_in_round_zero() -> None:
    reviews = planner()
    job = reviews.landed(state("1"), "abc123", ())
    assert job == ReviewJob(commits=("abc123",), round=0, kind=CommitReview(reviewed=("1",)))


def test_a_commit_review_carries_the_concerns_its_coder_raised_each_with_the_task() -> None:
    job = planner().landed(state("1"), "abc123", ("retries aren't bounded", "no docs"))
    assert job is not None
    assert job.concerns == (Concern("1", "retries aren't bounded"), Concern("1", "no docs"))


def test_a_landing_reviews_are_off_for_books_no_review_and_so_no_concerns() -> None:
    reviews = ReviewPlanner(ReviewLimits(), reviewing=lambda: False)
    assert reviews.landed(state("1"), "abc123", ("retries aren't bounded",)) is None


def test_held_work_of_a_planned_task_books_its_commit_review_and_lifts_the_pause() -> None:
    reviews = planner()
    reviews.paused = True
    job = reviews.book_held(state("1", origin="planner"), "h1", ("no docs",))
    assert job == ReviewJob(("h1",), 0, CommitReview(("1",), (Concern("1", "no docs"),)))
    assert not reviews.paused


@pytest.mark.parametrize(
    "held",
    [
        state("1", origin="review", batch="batch-1"),
        state("1", origin="nightly"),
    ],
    ids=["fix-batch", "triggered"],
)
def test_held_work_of_a_batch_or_another_origin_books_no_review(held: TaskState) -> None:
    reviews = planner()
    reviews.paused = True
    assert reviews.book_held(held, "h1", ()) is None
    assert reviews.paused


def test_held_work_books_no_review_while_reviews_are_off() -> None:
    reviews = ReviewPlanner(ReviewLimits(), reviewing=lambda: False)
    assert reviews.book_held(state("1"), "h1", ()) is None


HELD_JOB = ReviewJob(("h1abcdef9",), 0, CommitReview(("1",)))
LANDED_JOB = ReviewJob(("c9abcdef9",), 0, CommitReview(("1",)))


@pytest.mark.parametrize(
    ("job", "moved"),
    [
        (HELD_JOB, LANDED_JOB),
        (ReviewJob(("h1",), 0, CommitReview(("2",))), ReviewJob(("h1",), 0, CommitReview(("2",)))),
        (
            ReviewJob(("h1",), 1, BatchReview("batch-1", ("1",))),
            ReviewJob(("h1",), 1, BatchReview("batch-1", ("1",))),
        ),
    ],
    ids=["its-commit-review", "another-tasks", "a-batch-review"],
)
def test_only_a_tasks_own_commit_review_moves_to_the_commit_it_landed_as(
    job: ReviewJob, moved: ReviewJob
) -> None:
    assert move_commit_review(job, "1", job.commits[-1], "c9abcdef9") == moved


def test_a_review_of_work_the_task_ran_again_since_stays_at_the_commit_it_read() -> None:
    assert move_commit_review(HELD_JOB, "1", "h2abcdef9", "c9abcdef9") == HELD_JOB


def test_a_commit_review_whose_held_commit_isnt_known_moves_to_the_landed_commit() -> None:
    assert move_commit_review(HELD_JOB, "1", None, "c9abcdef9") == LANDED_JOB


@pytest.mark.parametrize(
    ("values", "moved"),
    [
        (
            {"commit": "h1abcde", "title": "Review commit h1abcde", "cap": "5"},
            {"commit": "c9abcde", "title": "Review commit c9abcde", "cap": "5"},
        ),
        (
            {"title": "Merge the findings of the review of commit h1abcde"},
            {"title": "Merge the findings of the review of commit c9abcde"},
        ),
        (
            {"commit": "h1abcde", "title": "Crash on empty input", "body": "h1abcde"},
            {"commit": "c9abcde", "title": "Crash on empty input", "body": "h1abcde"},
        ),
    ],
    ids=["lens", "merge-pass", "prover"],
)
def test_a_booked_tasks_values_name_the_landed_commit_in_place_of_the_held_one(
    values: dict[str, str], moved: dict[str, str]
) -> None:
    assert move_review_values(values, HELD_JOB, LANDED_JOB) == moved


def test_a_batch_review_gathers_the_concerns_of_its_landed_tasks_in_landing_order() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3", "4")
    assert reviews.landed(state("3", origin="review", batch=batch), "c3", ("b",)) is None
    assert reviews.ended(state("4", status="gave_up", origin="review", batch=batch)) is None
    job = reviews.landed(state("2", origin="review", batch=batch), "c2", ("a", "c"))
    assert job is not None
    assert job.concerns == (Concern("3", "b"), Concern("2", "a"), Concern("2", "c"))


def test_a_batch_keeps_its_landed_tasks_concerns_across_a_snapshot_and_restore() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    reviews.landed(state("2", origin="review", batch=batch), "c2", ("a",))
    again = planner()
    again.restore(reviews.snapshot())
    job = again.landed(state("3", origin="review", batch=batch), "c3", ())
    assert job is not None
    assert job.concerns == (Concern("2", "a"),)


def test_jobs_other_than_commit_and_batch_reviews_carry_no_concerns() -> None:
    assert set_review("mutation", "c1").concerns == ()
    assert ReviewJob(commits=("c1",), round=0, kind=SuperReview()).concerns == ()


def test_concerns_are_worded_as_claims_to_check_each_with_its_task() -> None:
    worded = word_concerns((Concern("3", "retries aren't bounded"), Concern("5", "no docs")))
    heading, *lines = worded.splitlines()
    assert "claim" in heading and "check it against the code" in heading
    assert lines == ["- Task 3: retries aren't bounded", "- Task 5: no docs"]


def test_no_concerns_are_worded_as_nothing() -> None:
    assert word_concerns(()) == ""


@pytest.mark.parametrize(
    "kind",
    [
        CommitReview(("1",), concerns=(Concern("1", "no docs"),)),
        BatchReview("batch-1", ("1",), concerns=(Concern("1", "no docs"),)),
    ],
    ids=["commit", "batch"],
)
def test_a_reviews_values_word_its_concerns(kind: JobKind) -> None:
    job = ReviewJob(commits=("abc1234def",), round=1, kind=kind)
    values = review_values(job, 5, ())
    assert values["concerns"] == word_concerns(job.concerns)
    assert values["concerns"].endswith("- Task 1: no docs")


def test_a_whole_reviews_values_carry_no_concerns() -> None:
    job = ReviewJob(commits=("abc1234def",), round=1, kind=SuperReview())
    assert "concerns" not in review_values(job, 5, ())


def test_a_review_opens_a_batch_its_suggestions_join_one_round_on() -> None:
    reviews = planner()
    job = reviews.landed(state("1"), "abc123", ())
    assert job is not None
    batch = reviews.open_batch(job)
    assert reviews.round_of(batch) == 1


def filled(reviews: ReviewPlanner, *tasks: str) -> str:
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    for task in tasks:
        reviews.added(batch, task)
    assert reviews.review_ended(batch) is None
    return batch


def test_a_batch_is_reviewed_once_all_its_tasks_have_finished() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.landed(state("2", origin="review", batch=batch), "c2", ()) is None
    job = reviews.landed(state("3", origin="review", batch=batch), "c3", ())
    assert job == ReviewJob(
        commits=("c2", "c3"), round=1, kind=BatchReview(batch, reviewed=("2", "3"))
    )


def test_batch_tasks_that_end_without_a_commit_still_finish_the_batch() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.ended(state("2", status="gave_up", origin="review", batch=batch)) is None
    job = reviews.landed(state("3", origin="review", batch=batch), "c3", ())
    assert job == ReviewJob(
        commits=("c3",), round=1, kind=BatchReview(batch, reviewed=("3",), missing=("2",))
    )


def test_a_batch_task_closed_by_its_proofs_finishes_without_being_missing() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3", "4")
    assert reviews.hear_proven(state("2", origin="review", batch=batch)) is None
    assert reviews.ended(state("3", status="gave_up", origin="review", batch=batch)) is None
    job = reviews.landed(state("4", origin="review", batch=batch), "c4", ())
    assert job == ReviewJob(
        commits=("c4",), round=1, kind=BatchReview(batch, reviewed=("4",), missing=("3",))
    )


def test_a_proven_task_outside_any_open_batch_queues_nothing() -> None:
    reviews = planner()
    assert reviews.hear_proven(state("2", origin="review", batch="batch-9")) is None


def test_a_batch_whose_tasks_all_failed_is_not_reviewed() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    assert reviews.ended(state("2", status="error", origin="review", batch=batch)) is None
    assert not reviews.paused


def test_a_batch_with_no_suggestions_is_closed_without_a_review() -> None:
    reviews = planner()
    batch = filled(reviews)
    assert batch not in reviews.open_batches


def last_round_job(reviews: ReviewPlanner) -> ReviewJob | None:
    """The job of the round-2 batch of ``reviews``, which allows two rounds."""
    first = filled(reviews, "2")
    job = reviews.landed(state("2", origin="review", batch=first), "c2", ())
    assert job is not None and job.round == 1
    second = reviews.open_batch(job)
    assert reviews.round_of(second) == 2
    reviews.added(second, "3")
    reviews.review_ended(second)
    return reviews.landed(state("3", origin="review", batch=second), "c3", ())


def test_the_last_rounds_batch_is_checked_for_verdicts_only_and_review_pauses() -> None:
    reviews = planner(rounds=2)
    job = last_round_job(reviews)
    assert job == ReviewJob(
        commits=("c3",), round=2, kind=BatchReview("batch-2", ("3",), scope="verdicts")
    )
    assert job.scope == "verdicts"
    assert reviews.paused


def test_a_batch_below_the_last_round_is_given_a_full_review_and_review_carries_on() -> None:
    reviews = planner(rounds=2)
    first = filled(reviews, "2")
    job = reviews.landed(state("2", origin="review", batch=first), "c2", ())
    assert job == ReviewJob(commits=("c2",), round=1, kind=BatchReview("batch-1", ("2",)))
    assert job.scope == "full"
    assert not reviews.paused


def test_a_batch_past_the_last_round_is_not_reviewed_and_review_pauses() -> None:
    reviews = planner(rounds=2)
    job = last_round_job(reviews)
    assert job is not None
    third = reviews.open_batch(job)
    reviews.added(third, "4")
    reviews.review_ended(third)
    assert reviews.landed(state("4", origin="review", batch=third), "c4", ()) is None
    assert reviews.paused


@pytest.mark.parametrize(("batch_round", "scope"), [(1, "full"), (2, "verdicts"), (3, "verdicts")])
def test_only_a_round_at_or_past_the_last_checks_verdicts_only(
    batch_round: int, scope: ReviewScope
) -> None:
    assert find_round_scope(batch_round, 2) == scope


@pytest.mark.parametrize(
    ("kind", "scope"),
    [
        (BatchReview("batch-1"), "full"),
        (BatchReview("batch-1", scope="verdicts"), "verdicts"),
        (CommitReview(), "full"),
    ],
)
def test_a_jobs_scope_is_the_one_its_batch_review_recorded(
    kind: JobKind, scope: ReviewScope
) -> None:
    assert ReviewJob(("c1",), 2, kind).scope == scope


def test_a_verdict_only_check_refuses_new_findings_and_a_full_review_doesnt() -> None:
    verdicts = BatchReview("batch-1", scope="verdicts")
    assert refuse_report_in(ReviewJob(("c1",), 1, verdicts)) == VERDICT_CHECK_REFUSED
    assert refuse_report_in(ReviewJob(("c1",), 5, BatchReview("batch-1"))) is None


def test_a_verdict_only_check_queues_the_lenses_judging_and_a_full_review_those_raised() -> None:
    raised = frozenset({"fit-reviewer", "bugs-reviewer"})
    assert narrow_lenses("verdicts", raised, ("bugs-reviewer",)) == {"bugs-reviewer"}
    assert narrow_lenses("full", raised, ("bugs-reviewer",)) == raised


def test_a_commit_from_the_users_task_resumes_review() -> None:
    reviews = planner(rounds=1)
    batch = filled(reviews, "2")
    reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert reviews.paused
    job = reviews.landed(state("9", origin="planner"), "c9", ())
    assert job is not None and job.round == 0
    assert not reviews.paused


def test_suggestions_are_capped_per_review() -> None:
    reviews = planner(cap=2)
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    assert reviews.refusal(batch, "One", tasks=()) is None
    reviews.added(batch, "2")
    assert reviews.refusal(batch, "Two", tasks=()) is None
    reviews.added(batch, "3")
    refusal = reviews.refusal(batch, "Three", tasks=())
    assert refusal is not None and "2" in refusal


def test_tasks_a_review_filed_into_batches_of_their_own_count_toward_its_cap() -> None:
    reviews = planner(cap=2)
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    assert reviews.refusal(batch, "One", tasks=(), elsewhere=1) is None
    reviews.added(batch, "2")
    refusal = reviews.refusal(batch, "Two", tasks=(), elsewhere=1)
    assert refusal is not None and "2" in refusal


def test_a_fix_batch_is_reviewed_once_its_task_lands_as_no_review_fills_it() -> None:
    reviews = planner()
    batch = reviews.open_fix_batch(2)
    reviews.added(batch, "4", "Fix the crash")
    assert reviews.round_of(batch) == 2 and not reviews.filling(batch)
    job = reviews.landed(state("4", origin="review", batch=batch), "c4", ())
    assert job == ReviewJob(commits=("c4",), round=2, kind=BatchReview(batch, reviewed=("4",)))
    assert batch not in reviews.open_batches


def test_suggestions_already_queued_are_refused() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    queued = (state("5", status="pending", prompt="Add tests for parse\nmore"),)
    refusal = reviews.refusal(batch, "  add TESTS for parse ", tasks=queued)
    assert refusal == "Task 5 already covers that."


def test_a_suggestion_a_finished_task_covers_is_refused_with_its_id() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    finished = (state("5", status="completed", prompt="Add tests for parse"),)
    assert reviews.refusal(batch, "Add tests for parse", finished) == "Task 5 already covers that."


def test_a_suggestion_a_task_of_any_status_covers_is_refused() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    statuses: tuple[TaskStatus, ...] = (
        "draft",
        "running",
        "verifying",
        "unverified",
        "gave_up",
        "error",
        "cancelled",
    )
    for status in statuses:
        covered = (state("5", status=status, prompt="Add tests"),)
        assert reviews.refusal(batch, "Add tests", covered) == "Task 5 already covers that."


def test_a_reworded_suggestion_is_accepted() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "2", "Add tests for parse")
    covered = (state("5", status="completed", prompt="Add tests for parse"),)
    assert reviews.refusal(batch, "Add parse tests", covered) is None


def test_a_suggestion_an_earlier_review_made_is_refused_once_its_task_is_gone() -> None:
    reviews = planner()
    first = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(first, "2", "Add tests for parse\nmore")
    assert reviews.removed(state("2", status="pending", origin="review", batch=first)) is None
    second = reviews.open_batch(ReviewJob(commits=("b",), round=0, kind=CommitReview()))
    refusal = reviews.refusal(second, "  add TESTS for parse ", ())
    assert refusal == "An earlier review already suggested that."


def test_a_suggestion_still_on_the_board_is_refused_by_its_task() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "2", "Add tests")
    queued = (state("2", status="pending", origin="review", batch=batch, prompt="Add tests"),)
    assert reviews.refusal(batch, "Add tests", queued) == "Task 2 already covers that."


def test_a_fix_joining_a_batch_is_not_remembered_as_a_suggestion() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "3")
    assert reviews.snapshot().suggested == ()


def test_a_closed_batch_and_the_cap_are_refused_before_a_repeat() -> None:
    reviews = planner(cap=1)
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "2", "Add tests")
    refusal = reviews.refusal(batch, "Add tests", ())
    assert refusal is not None and "1 tasks" in refusal
    assert reviews.review_ended(batch) is None
    refusal = reviews.refusal(batch, "Add tests", ())
    assert refusal is not None and "review is over" in refusal


def test_tasks_outside_any_batch_from_reviews_are_not_reviewed() -> None:
    reviews = planner()
    assert reviews.landed(state("4", origin="review"), "c4", ()) is None
    assert reviews.ended(state("4", status="error")) is None


def test_a_batch_with_suggestions_stays_open_after_its_review() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    assert batch in reviews.open_batches


def test_a_task_whose_fix_carries_its_work_on_is_not_missing() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.ended(state("2", status="unverified", origin="review", batch=batch)) is None
    job = reviews.landed(state("3", origin="review", batch=batch), "c3", ())
    assert job == ReviewJob(commits=("c3",), round=1, kind=BatchReview(batch, reviewed=("3",)))


def test_a_batch_review_names_the_tasks_that_landed_in_task_order() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3", "4")
    assert reviews.landed(state("4", origin="review", batch=batch), "c4", ()) is None
    assert reviews.ended(state("3", status="unverified", origin="review", batch=batch)) is None
    job = reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert job is not None and job.reviewed == ("2", "4")


def test_a_super_review_reviews_no_particular_task() -> None:
    assert planner().start_super_review("abc").reviewed == ()


def test_a_lane_snapshot_given_jobs_of_kinds_already_built_keeps_them() -> None:
    saved = {"planner": {}, "jobs": {"2": {"commits": ["c1"], "round": 0, "kind": SuperReview()}}}
    snapshot = LaneSnapshot.model_validate(saved)
    assert snapshot.jobs["2"] == ReviewJob(commits=("c1",), round=0, kind=SuperReview())


def test_landing_after_its_batch_closed_is_not_reviewed_again() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert reviews.landed(state("2", origin="review", batch=batch), "c2", ()) is None


QUEUED = "Tasks already queued (don't suggest these):"
LANDED = "Landed since (check your findings against these):"
SAMPLED = "Sampled files (read these too):"


def test_a_commit_reviews_values_are_its_title_its_limit_and_what_it_is_told() -> None:
    job = ReviewJob(commits=("abc1234def",), round=0, kind=CommitReview())
    landed = LandedSince(("Add B", "Add C"), ("b.py",), ("src/a.py",))
    assert review_values(job, 5, ("Add tests", "Rename x"), landed) == {
        "commit": "abc1234",
        "cap": "5",
        "title": "Review commit abc1234",
        "missing": "",
        "concerns": "",
        "queued": f"{QUEUED}\n- Add tests\n- Rename x",
        "landed_since": f"{LANDED}\n- Add B\n- Add C",
        "own_findings": "",
        "test_changes": "",
    }


def test_a_commit_reviews_values_with_nothing_queued_or_landed_leave_them_empty() -> None:
    values = review_values(ReviewJob(commits=("abc1234def",), round=0, kind=CommitReview()), 5, ())
    assert (values["queued"], values["landed_since"]) == ("", "")


def test_a_batch_reviews_values_name_its_commits_and_what_did_not_land() -> None:
    job = ReviewJob(
        commits=("a" * 10, "b" * 10), round=1, kind=BatchReview("batch-1", missing=("7", "9"))
    )
    values = review_values(job, 3, ())
    assert (values["commit"], values["cap"]) == ("bbbbbbb", "3")
    assert values["title"] == "Review the 2 commits made for review batch-1"
    assert values["missing"] == (
        "Task 7 of that review ended without landing a commit.\n\n"
        "Task 9 of that review ended without landing a commit."
    )


def test_a_reviews_values_name_only_so_many_queued_tasks_and_count_the_rest() -> None:
    job = ReviewJob(commits=("abc1234def",), round=0, kind=SuperReview())
    pending = tuple(f"Task {n}" for n in range(MAX_PENDING + 3))
    names = [f"- {line}" for line in pending[:MAX_PENDING]]
    assert review_values(job, 10, pending)["queued"] == "\n".join([QUEUED, *names, "- and 3 more"])


def test_a_reviews_values_list_exactly_the_limit_without_a_count() -> None:
    job = ReviewJob(commits=("a",), round=0, kind=CommitReview())
    queued = review_values(job, 5, tuple(f"Task {n}" for n in range(MAX_PENDING)))["queued"]
    assert queued.endswith(f"- Task {MAX_PENDING - 1}") and "more" not in queued


def test_a_reviews_values_name_only_so_many_landed_commits_and_count_the_rest() -> None:
    job = ReviewJob(commits=("a" * 10, "b" * 10), round=1, kind=BatchReview("batch-1"))
    landed = tuple(f"Commit {n}" for n in range(MAX_LANDED + 5))
    names = [f"- {line}" for line in landed[:MAX_LANDED]]
    listed = review_values(job, 5, (), LandedSince(landed))["landed_since"]
    assert listed == "\n".join([LANDED, *names, "- and 5 more"])
    assert MAX_LANDED == 40


VALUES = {"commit": "abc1234", "diff": "+new", "landed_since": ""}


def test_a_reviews_values_told_what_landed_list_it_oldest_first_and_keep_the_rest() -> None:
    told = tell_landed_since(VALUES, ("Add B", "Add C"))
    assert told == VALUES | {"landed_since": f"{LANDED}\n- Add B\n- Add C"}


def test_a_reviews_values_told_again_what_landed_list_only_the_latest() -> None:
    first = tell_landed_since(VALUES, ("Add B",))
    assert tell_landed_since(first, ("Add B", "Add C")) == tell_landed_since(
        VALUES, ("Add B", "Add C")
    )


def test_a_reviews_values_told_again_that_nothing_landed_list_nothing() -> None:
    first = tell_landed_since(VALUES, ("Add B",))
    assert tell_landed_since(first, ()) == VALUES


def test_a_reviews_values_told_that_too_many_landed_name_only_so_many() -> None:
    subjects = tuple(f"Commit {n}" for n in range(MAX_LANDED + 5))
    listed = tell_landed_since(VALUES, subjects)["landed_since"].split(f"{LANDED}\n", 1)[1]
    names = [f"- {line}" for line in subjects[:MAX_LANDED]]
    assert listed == "\n".join([*names, "- and 5 more"])


SINCE_SUPER = "Commits since the last super review:"
FILES = "Files they changed:"
FIRST_RUN = (
    "This is your first run; call list_findings without since, and read only the window your"
    " instructions give."
)
SUPER = ReviewJob(commits=("abc1234def",), round=0, kind=SuperReview())

KNOWLEDGE = ReviewJob(commits=("abc1234def",), round=0, kind=KnowledgeReview())


def test_a_super_reviews_values_list_the_commits_since_the_last_and_their_files_sorted() -> None:
    landed = LandedSince(("Add D", "Add E"), ("src/e.py", "README.md", "src/d.py"), ("src/a.py",))
    assert review_values(SUPER, 10, ("Add tests",), landed) == {
        "commit": "abc1234",
        "cap": "10",
        "queued": f"{QUEUED}\n- Add tests",
        "since_commits": f"{SINCE_SUPER}\n- Add D\n- Add E",
        "changed_files": f"{FILES}\n- README.md\n- src/d.py\n- src/e.py",
        "last_commit": "",
        "last_run": FIRST_RUN,
        "sample": f"{SAMPLED}\n- src/a.py",
        "touched_concepts": "",
        "concept_sample": "",
        "all_concepts": "",
    }


def test_a_knowledge_reviews_values_head_the_commits_since_the_last_of_its_kind() -> None:
    values = review_values(KNOWLEDGE, 10, (), LandedSince(("Add D",)))
    assert values["since_commits"] == "Commits since the last knowledge review:\n- Add D"


LESSONS = ReviewJob(commits=("abc1234def",), round=0, kind=OwnReview("lessons"))


def test_a_review_of_its_owns_values_head_the_commits_since_its_own_last_run() -> None:
    values = review_values(LESSONS, 10, (), LandedSince(("Add D",)))
    assert values["since_commits"] == "Commits since the last lessons run:\n- Add D"


def test_a_whole_reviews_last_commit_is_the_full_commit_it_lists_since() -> None:
    landed = LandedSince(("Add D",), since="0123456789abcdef")
    assert review_values(LESSONS, 10, (), landed)["last_commit"] == "0123456789abcdef"


def test_a_whole_reviews_last_run_on_a_first_run_says_so_and_names_no_commit() -> None:
    assert review_values(LESSONS, 10, (), LandedSince(("Add D",)))["last_run"] == FIRST_RUN


def test_a_whole_reviews_last_run_names_its_last_commit_for_list_findings() -> None:
    landed = LandedSince(("Add D",), since="0123456789abcdef")
    assert review_values(LESSONS, 10, (), landed)["last_run"] == (
        "Your last run was at commit 0123456789abcdef; call list_findings with since set to"
        " 0123456789abcdef."
    )


def test_a_knowledge_reviews_values_list_the_concepts_as_a_super_review_lists_files() -> None:
    landed = LandedSince(("Add D",), ("src/d.py",), (), ("docs/a.md",), ("docs/b.md",), ("x",))
    assert review_values(KNOWLEDGE, 10, (), landed) == {
        "commit": "abc1234",
        "cap": "10",
        "queued": "",
        "since_commits": "Commits since the last knowledge review:\n- Add D",
        "changed_files": f"{FILES}\n- src/d.py",
        "last_commit": "",
        "last_run": FIRST_RUN,
        "sample": "",
        "touched_concepts": "Concepts the changes touched (read these):\n- docs/a.md",
        "concept_sample": "Sampled concepts (read these too):\n- docs/b.md",
        "all_concepts": "Every concept (read each):\n- x",
    }


def test_a_sets_report_reviews_values_title_it_by_its_commit() -> None:
    assert review_values(set_review("mutation", "abc1234def"), 5, ()) == {
        "commit": "abc1234",
        "cap": "5",
        "title": "Review commit abc1234",
        "missing": "",
        "concerns": "",
        "queued": "",
        "landed_since": "",
        "own_findings": "",
        "test_changes": "",
    }


def test_a_super_reviews_values_list_every_commit_since_the_last() -> None:
    subjects = tuple(f"Commit {n}" for n in range(MAX_LANDED + 5))
    listed = review_values(SUPER, 10, (), LandedSince(subjects))["since_commits"]
    assert listed == "\n".join([SINCE_SUPER, *(f"- {subject}" for subject in subjects)])


def test_a_super_reviews_values_name_only_so_many_files_and_count_the_rest() -> None:
    files = tuple(f"src/f{n:03}.py" for n in range(MAX_FILES + 20))
    values = review_values(SUPER, 10, (), LandedSince(("Add F",), files[::-1]))
    names = [f"- {path}" for path in files[:MAX_FILES]]
    assert values["changed_files"] == "\n".join([FILES, *names, "- and 20 more"])
    assert MAX_FILES == 100


def test_a_super_reviews_values_with_no_commits_since_the_last_list_neither() -> None:
    for landed in (LandedSince(), LandedSince((), ("b.py",))):
        values = review_values(SUPER, 10, (), landed)
        assert (values["queued"], values["since_commits"], values["changed_files"]) == ("", "", "")
        assert values["sample"] == ""


def test_a_super_reviews_values_with_commits_that_changed_no_files_list_no_files() -> None:
    values = review_values(SUPER, 10, (), LandedSince(("Empty commit",)))
    assert values["since_commits"] == f"{SINCE_SUPER}\n- Empty commit"
    assert values["changed_files"] == ""


def test_a_first_super_reviews_values_list_the_sampled_files_alone() -> None:
    values = review_values(SUPER, 10, (), LandedSince(sampled=("src/a.py", "src/b.cpp")))
    assert values["sample"] == f"{SAMPLED}\n- src/a.py\n- src/b.cpp"
    assert (values["since_commits"], values["changed_files"]) == ("", "")


TOUCHED = "Concepts the changes touched (read these):"
CONCEPTS = "Sampled concepts (read these too):"
EVERY = "Every concept (read each):"


def test_a_super_reviews_values_list_the_touched_and_sampled_concepts_under_headings() -> None:
    landed = LandedSince(
        touched_concepts=("docs/a.md", "docs/b.md (unreadable: why)"), sampled_concepts=("c",)
    )
    values = review_values(SUPER, 10, (), landed)
    assert values["touched_concepts"] == f"{TOUCHED}\n- docs/a.md\n- docs/b.md (unreadable: why)"
    assert values["concept_sample"] == f"{CONCEPTS}\n- c"


def test_a_super_reviews_values_without_concepts_leave_them_empty() -> None:
    values = review_values(SUPER, 10, (), LandedSince(sampled=("src/a.py",)))
    assert (values["touched_concepts"], values["concept_sample"]) == ("", "")
    assert values["all_concepts"] == ""


def test_a_super_reviews_values_list_every_concept_under_its_heading() -> None:
    landed = LandedSince(every_concept=("docs/a.md", "docs/b.md (unreadable: why)"))
    values = review_values(SUPER, 10, (), landed)
    assert values["all_concepts"] == f"{EVERY}\n- docs/a.md\n- docs/b.md (unreadable: why)"


def test_the_tasks_still_to_run_or_running_are_listed_by_their_first_lines() -> None:
    tasks = (
        state("1", status="completed", prompt="Done already"),
        state("2", status="pending", prompt="  Add tests \n\nPlease."),
        state("3", status="running", prompt="Rename x"),
        state("4", status="verifying", prompt="Tidy"),
        state("5", status="draft", prompt="A draft"),
        state("6", status="gave_up", prompt="Gave up"),
    )
    assert pending_titles(tasks) == ("Add tests", "Rename x", "Tidy")


def orbits(task_id: str, status: TaskStatus, role: str) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=f"A {role} task", role=role), status=status)


def test_the_tasks_orbit_queued_for_itself_are_not_listed() -> None:
    tasks = (
        orbits("1", "pending", REVIEWER),
        orbits("2", "running", STYLE_REVIEWER),
        orbits("3", "verifying", LOGIC_REVIEWER),
        state("4", status="pending", prompt="Add tests"),
        state("5", status="running", prompt="Rename x"),
        state("6", status="verifying", prompt="Tidy"),
    )
    assert pending_titles(tasks) == ("Add tests", "Rename x", "Tidy")


_DIFF_MARK = "\n… (diff trimmed)"


def test_long_diffs_are_trimmed_from_the_end_to_the_limit_mark_included() -> None:
    quoted = quote_diff({"commit": "a"}, "d" * (MAX_DIFF_CHARACTERS + 50))
    trimmed = "d" * (MAX_DIFF_CHARACTERS - len(_DIFF_MARK)) + _DIFF_MARK
    assert quoted == {"commit": "a", "diff": trimmed}
    assert len(trimmed) == MAX_DIFF_CHARACTERS


def test_a_diff_that_fits_its_limit_is_quoted_whole() -> None:
    diff = "d" * MAX_DIFF_CHARACTERS
    assert quote_diff({}, diff) == {"diff": diff}


def test_a_diff_one_past_its_limit_is_trimmed_with_the_mark_inside() -> None:
    diff = "d" * (MAX_DIFF_CHARACTERS + 1)
    trimmed = "d" * (MAX_DIFF_CHARACTERS - len(_DIFF_MARK)) + _DIFF_MARK
    assert quote_diff({}, diff) == {"diff": trimmed}


def test_a_super_review_is_of_the_whole_codebase_at_its_commit() -> None:
    job = planner().start_super_review("abc")
    assert job == ReviewJob(commits=("abc",), round=0, kind=SuperReview())


def test_a_super_review_starts_from_the_commit_it_reviews_after_the_first() -> None:
    reviews = planner()
    assert reviews.last_super_commit is None
    reviews.start_super_review("abc")
    assert reviews.last_super_commit == "abc"
    reviews.start_super_review("def")
    assert reviews.super_count == SuperReviewCount(0, "def", 2)


def test_starting_a_super_review_leaves_the_count_to_its_trigger() -> None:
    reviews = planner()
    reviews.counts = {SUPER_REVIEW: 4, "nightly": 2}
    reviews.start_super_review("abc")
    assert reviews.counts == {SUPER_REVIEW: 4, "nightly": 2}


def test_the_super_review_count_is_the_super_review_triggers_and_that_ones_commit() -> None:
    reviews = planner()
    assert reviews.super_count == SuperReviewCount(0, None)
    reviews.counts = {SUPER_REVIEW: 1, "nightly": 5}
    assert reviews.super_count == SuperReviewCount(1, None)
    reviews.super_count = SuperReviewCount(2, "abc")
    assert (reviews.counts, reviews.last_super_commit) == ({SUPER_REVIEW: 2, "nightly": 5}, "abc")


def test_the_super_review_count_holds_the_super_reviews_and_the_files_each_last_sampled() -> None:
    reviews = planner()
    reviews.super_count = SuperReviewCount(1, "abc", 4, {"a.py": 2})
    assert (reviews.super_reviews, reviews.sampled) == (4, {"a.py": 2})
    assert reviews.super_count == SuperReviewCount(1, "abc", 4, {"a.py": 2})


def test_each_super_review_queued_counts_one_more_super_review() -> None:
    reviews = planner()
    assert reviews.super_reviews == 0
    reviews.start_super_review("abc")
    reviews.start_super_review("def")
    assert reviews.super_reviews == 2


def test_a_knowledge_review_is_booked_as_a_knowledge_review_of_its_commit() -> None:
    job = planner().start_named_review("knowledge-review", "abc", KnowledgeReview())
    assert job == ReviewJob(commits=("abc",), round=0, kind=KnowledgeReview())


def test_a_review_of_its_own_keeps_its_commit_beside_the_knowledge_reviews() -> None:
    reviews = planner()
    reviews.super_count = SuperReviewCount(4, "s1", 2, {"a.py": 2})
    reviews.start_named_review("knowledge-review", "abc", KnowledgeReview())
    job = reviews.start_named_review("lessons", "def", OwnReview("lessons"))
    assert job == ReviewJob(commits=("def",), round=0, kind=OwnReview("lessons"))
    assert reviews.super_count == SuperReviewCount(
        4, "s1", 2, {"a.py": 2}, KnowledgeCount({"knowledge-review": "abc", "lessons": "def"})
    )


def test_a_knowledge_review_keeps_its_commit_by_trigger_and_leaves_the_super_reviews() -> None:
    reviews = planner()
    reviews.super_count = SuperReviewCount(4, "s1", 2, {"a.py": 2})
    reviews.start_named_review("knowledge-review", "abc", KnowledgeReview())
    reviews.start_named_review("sweep", "def", KnowledgeReview())
    reviews.start_named_review("knowledge-review", "ghi", KnowledgeReview())
    assert reviews.super_count == SuperReviewCount(
        4, "s1", 2, {"a.py": 2}, KnowledgeCount({"knowledge-review": "ghi", "sweep": "def"})
    )


def test_the_knowledge_count_is_restored_with_the_super_review_count() -> None:
    reviews = planner()
    knowledge = KnowledgeCount({"knowledge-review": "abc"}, 3, {"docs/a.md": 3})
    reviews.super_count = SuperReviewCount(knowledge=knowledge)
    assert reviews.knowledge == knowledge


def concepts_of(*paths: str) -> tuple[Concept, ...]:
    return tuple(Concept(path, "concept", path, None, ()) for path in paths)


def test_each_concept_sample_rotates_and_counts_one_more_knowledge_review() -> None:
    reviews = ReviewPlanner(ReviewLimits(knowledge_sample=1))
    concepts = concepts_of("docs/a.md", "docs/b.md")
    samples = [reviews.sample_concepts(concepts, (), first) for _ in range(3)]
    assert samples == [concepts[:1], concepts[1:], concepts[:1]]
    assert reviews.knowledge == KnowledgeCount({}, 3, {"docs/a.md": 3, "docs/b.md": 2})


def test_a_concept_sample_leaves_out_the_touched_and_forgets_concepts_gone() -> None:
    reviews = ReviewPlanner(ReviewLimits(knowledge_sample=5))
    reviews.knowledge = KnowledgeCount(reviews=1, sampled={"docs/gone.md": 1})
    concepts = concepts_of("docs/a.md", "docs/b.md")
    assert reviews.sample_concepts(concepts, concepts[:1], first) == concepts[1:]
    assert reviews.knowledge.sampled == {"docs/b.md": 2}


def test_a_concept_sample_of_size_zero_samples_none() -> None:
    reviews = ReviewPlanner(ReviewLimits(knowledge_sample=0))
    assert reviews.sample_concepts(concepts_of("docs/a.md"), (), first) == ()


ABC = ("a.py", "b.py", "c.py")
UNCOUNTED = SuperReviewCount()


def sampling(size: int, count: SuperReviewCount = UNCOUNTED) -> ReviewPlanner:
    reviews = ReviewPlanner(ReviewLimits(super_sample=size))
    reviews.super_count = count
    return reviews


def sampled_by_next(
    reviews: ReviewPlanner, choose: Choose, tracked: Sequence[str] = ABC
) -> tuple[str, ...]:
    reviews.start_super_review("abc")
    return reviews.sample(tracked, (), (), choose)


def first(paths: Sequence[str], size: int) -> list[str]:
    return list(paths[:size])


def last(paths: Sequence[str], size: int) -> list[str]:
    return list(paths[::-1][:size])


def test_the_second_super_review_samples_the_file_never_sampled_and_one_of_the_rest() -> None:
    reviews = sampling(2)
    assert sampled_by_next(reviews, first) == ("a.py", "b.py")
    assert reviews.sampled == {"a.py": 1, "b.py": 1}
    after = reviews.super_count
    assert sampled_by_next(reviews, first) == ("a.py", "c.py")
    reviews.super_count = after
    assert sampled_by_next(reviews, last) == ("b.py", "c.py")


def test_the_sample_rotates_through_every_file_before_any_comes_up_again() -> None:
    reviews = sampling(1, SuperReviewCount(super_reviews=3, sampled={"a.py": 1, "b.py": 3}))
    samples = [sampled_by_next(reviews, first) for _ in range(3)]
    assert samples == [("c.py",), ("a.py",), ("b.py",)]
    assert reviews.super_count == SuperReviewCount(0, "abc", 6, {"a.py": 5, "b.py": 6, "c.py": 4})


def test_a_file_no_longer_tracked_is_forgotten_when_the_next_super_review_samples() -> None:
    reviews = sampling(1, SuperReviewCount(super_reviews=1, sampled={"gone.py": 1, "a.py": 1}))
    assert sampled_by_next(reviews, first, ("a.py", "b.py")) == ("b.py",)
    assert reviews.sampled == {"a.py": 1, "b.py": 2}


def test_a_super_review_sampling_nothing_still_forgets_files_no_longer_tracked() -> None:
    reviews = sampling(0, SuperReviewCount(super_reviews=1, sampled={"gone.py": 1}))
    assert sampled_by_next(reviews, first) == ()
    assert reviews.super_count == SuperReviewCount(0, "abc", 2, {})


def test_the_sample_leaves_out_the_files_changed_and_those_outside_the_mapped_paths() -> None:
    reviews = sampling(10)
    reviews.start_super_review("abc")
    tracked = ("src/a.py", "src/b.py", "tools/c.py")
    assert reviews.sample(tracked, ["src"], ["src/a.py"], first) == ("src/b.py",)


@pytest.mark.parametrize("whole", [None, KnowledgeReview(), OwnReview("lessons")])
def test_a_whole_reviews_batch_has_its_own_cap(whole: NamedWholeKind | None) -> None:
    reviews = ReviewPlanner(ReviewLimits(rounds=3, suggestions=1, super_suggestions=2))
    started = (
        reviews.start_super_review("abc")
        if whole is None
        else reviews.start_named_review("docs", "abc", whole)
    )
    batch = reviews.open_batch(started)
    assert reviews.round_of(batch) == 1
    for task_id in ("2", "3"):
        assert reviews.refusal(batch, f"Task {task_id}", tasks=()) is None
        reviews.added(batch, task_id)
    refusal = reviews.refusal(batch, "Task 4", tasks=())
    assert refusal is not None and "2 tasks" in refusal


@pytest.mark.parametrize(
    ("kind", "cap"),
    [
        (CommitReview(), 1),
        (BatchReview("batch-1"), 1),
        (SetReview("security"), 1),
        (SuperReview(), 2),
        (KnowledgeReview(), 2),
        (OwnReview("lessons"), 2),
    ],
)
def test_only_super_and_knowledge_reviews_take_the_super_suggestions_cap(
    kind: JobKind, cap: int
) -> None:
    reviews = ReviewPlanner(ReviewLimits(suggestions=1, super_suggestions=2))
    assert reviews.cap(ReviewJob(commits=("abc",), round=0, kind=kind)) == cap


def test_a_batchs_cap_is_the_one_it_opened_with_even_once_restored_under_other_limits() -> None:
    reviews = ReviewPlanner(ReviewLimits(suggestions=1, super_suggestions=2))
    batch = reviews.open_batch(ReviewJob(commits=("abc",), round=0, kind=CommitReview()))
    whole = reviews.open_batch(reviews.start_super_review("abc"))
    again = ReviewPlanner(ReviewLimits(suggestions=4, super_suggestions=8))
    again.restore(reviews.snapshot())
    assert (again.cap_of(batch), again.cap_of(whole)) == (1, 2)


def test_a_batch_is_not_reviewed_while_its_review_is_still_suggesting() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "2")
    assert reviews.landed(state("2", origin="review", batch=batch), "c2", ()) is None
    assert reviews.refusal(batch, "More", tasks=()) is None
    reviews.added(batch, "3")
    assert reviews.landed(state("3", origin="review", batch=batch), "c3", ()) is None
    job = reviews.review_ended(batch)
    assert job == ReviewJob(
        commits=("c2", "c3"), round=1, kind=BatchReview(batch, reviewed=("2", "3"))
    )
    assert batch not in reviews.open_batches


def test_a_batch_still_working_when_its_review_ends_is_reviewed_later() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "2")
    assert reviews.review_ended(batch) is None
    assert batch in reviews.open_batches
    job = reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert job == ReviewJob(commits=("c2",), round=1, kind=BatchReview(batch, reviewed=("2",)))


def test_suggesting_into_a_closed_batch_is_refused() -> None:
    reviews = planner()
    batch = filled(reviews)
    refusal = reviews.refusal(batch, "Late", tasks=())
    assert refusal is not None and "over" in refusal


def test_suggesting_into_a_batch_whose_review_ended_is_refused() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    assert batch in reviews.open_batches
    refusal = reviews.refusal(batch, "Late", tasks=())
    assert refusal is not None and "review is over" in refusal


def test_a_batch_is_filling_only_while_its_review_runs() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "2")
    assert reviews.filling(batch)
    reviews.review_ended(batch)
    assert not reviews.filling(batch)
    assert not reviews.filling("batch-9")


def test_removing_a_batchs_last_unfinished_task_has_the_batch_reviewed_without_it() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.landed(state("2", origin="review", batch=batch), "c2", ()) is None
    job = reviews.removed(state("3", status="pending", origin="review", batch=batch))
    assert job == ReviewJob(commits=("c2",), round=1, kind=BatchReview(batch, reviewed=("2",)))
    assert reviews.open_batches == ()


def test_after_a_removal_the_batch_is_reviewed_once_the_rest_finish() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.removed(state("2", status="pending", origin="review", batch=batch)) is None
    job = reviews.landed(state("3", origin="review", batch=batch), "c3", ())
    assert job == ReviewJob(commits=("c3",), round=1, kind=BatchReview(batch, reviewed=("3",)))


def test_a_removed_task_that_ended_without_a_commit_is_not_reported_missing() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.ended(state("2", status="gave_up", origin="review", batch=batch)) is None
    assert reviews.removed(state("2", status="gave_up", origin="review", batch=batch)) is None
    job = reviews.landed(state("3", origin="review", batch=batch), "c3", ())
    assert job == ReviewJob(commits=("c3",), round=1, kind=BatchReview(batch, reviewed=("3",)))


def test_removing_a_batchs_only_task_closes_it_with_nothing_to_review() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    assert reviews.removed(state("2", status="pending", origin="review", batch=batch)) is None
    assert reviews.open_batches == ()
    assert not reviews.paused


def test_removing_a_task_of_a_batch_still_filling_leaves_it_open() -> None:
    reviews = planner()
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    reviews.added(batch, "2")
    assert reviews.removed(state("2", status="pending", origin="review", batch=batch)) is None
    assert reviews.open_batches == (batch,)
    assert reviews.review_ended(batch) is None
    assert not reviews.open_batches


def test_removing_a_task_outside_any_open_batch_changes_nothing() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    assert reviews.removed(state("1")) is None
    assert reviews.removed(state("9", origin="review", batch="batch-7")) is None
    assert reviews.open_batches == (batch,)


def test_a_reopened_task_holds_its_batch_open_until_it_finishes_again() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.ended(state("2", status="error", origin="review", batch=batch)) is None
    reviews.reopened(state("2", status="pending", origin="review", batch=batch))
    assert reviews.landed(state("3", origin="review", batch=batch), "c3", ()) is None
    job = reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert job == ReviewJob(
        commits=("c3", "c2"), round=1, kind=BatchReview(batch, reviewed=("2", "3"))
    )


def test_a_reopened_task_that_had_landed_is_waited_for_again() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.landed(state("2", origin="review", batch=batch), "c2", ()) is None
    reviews.reopened(state("2", status="pending", origin="review", batch=batch))
    assert reviews.landed(state("3", origin="review", batch=batch), "c3", ()) is None
    assert reviews.open_batches == (batch,)


def test_reopening_a_task_outside_any_open_batch_changes_nothing() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    reviews.reopened(state("1", status="pending"))
    reviews.reopened(state("9", status="pending", origin="review", batch="batch-7"))
    job = reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert job == ReviewJob(commits=("c2",), round=1, kind=BatchReview(batch, reviewed=("2",)))


def busy() -> ReviewPlanner:
    reviews = planner(rounds=1, cap=2)
    done = filled(reviews, "2")
    reviews.landed(state("2", origin="review", batch=done), "c2", ())
    waiting = filled(reviews, "3", "4")
    reviews.ended(state("3", status="gave_up", origin="review", batch=waiting))
    reviews.open_batch(ReviewJob(commits=("c5",), round=0, kind=CommitReview()))
    reviews.added("batch-3", "7", "Tidy imports")
    reviews.removed(state("7", status="pending", origin="review", batch="batch-3"))
    return reviews


def restored(snapshot: PlannerSnapshot) -> ReviewPlanner:
    reviews = planner(rounds=1, cap=2)
    reviews.restore(PlannerSnapshot.model_validate_json(snapshot.model_dump_json()))
    return reviews


def test_a_snapshot_holds_the_planners_session_state() -> None:
    reviews = planner(rounds=1, cap=2)
    batch = filled(reviews, "2", "3")
    reviews.ended(state("2", status="gave_up", origin="review", batch=batch))
    reviews.landed(state("3", origin="review", batch=batch), "c3", ())
    reviews.open_batch(ReviewJob(commits=("c4",), round=0, kind=CommitReview()))
    assert reviews.snapshot() == PlannerSnapshot(
        paused=True,
        next_batch=3,
        batches={"batch-2": BatchSnapshot(round=1, cap=2)},
    )


def test_a_snapshot_survives_json_and_restores_the_same_state() -> None:
    reviews = busy()
    assert reviews.snapshot().suggested == ("tidy imports",)
    assert restored(reviews.snapshot()).snapshot() == reviews.snapshot()


def test_a_restored_planner_remembers_the_suggestions_made_before() -> None:
    again = restored(busy().snapshot())
    refusal = again.refusal("batch-3", "TIDY imports", ())
    assert refusal == "An earlier review already suggested that."


def test_a_snapshot_saved_before_suggestions_were_remembered_still_loads() -> None:
    saved = {"paused": False, "next_batch": 2, "batches": {}}
    assert PlannerSnapshot.model_validate(saved).suggested == ()


def accepting(count: int) -> ReviewPlanner:
    reviews = planner(cap=count)
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    for number in range(count):
        reviews.added(batch, str(number), f"Title {number}")
    return reviews


def test_past_the_limit_a_snapshot_holds_only_the_newest_accepted_titles() -> None:
    reviews = accepting(MAX_ACCEPTED_TITLES + 3)
    newest = tuple(f"title {n}" for n in range(3, MAX_ACCEPTED_TITLES + 3))
    assert reviews.snapshot().suggested == newest


def test_a_title_within_the_limit_is_still_refused_as_an_earlier_suggestion() -> None:
    reviews = accepting(MAX_ACCEPTED_TITLES + 3)
    batch = reviews.open_batch(ReviewJob(commits=("b",), round=0, kind=CommitReview()))
    refusal = reviews.refusal(batch, "Title 3", ())
    assert refusal == "An earlier review already suggested that."


def test_the_oldest_title_dropped_past_the_limit_is_accepted_again() -> None:
    reviews = accepting(MAX_ACCEPTED_TITLES + 3)
    batch = reviews.open_batch(ReviewJob(commits=("b",), round=0, kind=CommitReview()))
    assert reviews.refusal(batch, "Title 0", ()) is None


def test_a_title_accepted_again_counts_as_the_newest() -> None:
    reviews = accepting(2)
    reviews.added("batch-1", "9", "TITLE 0")
    assert reviews.snapshot().suggested == ("title 1", "title 0")


def test_a_bounded_snapshot_survives_json_and_restores_the_same_titles() -> None:
    reviews = accepting(MAX_ACCEPTED_TITLES + 3)
    assert restored(reviews.snapshot()).snapshot().suggested == reviews.snapshot().suggested


def test_restoring_more_titles_than_the_limit_keeps_the_newest() -> None:
    saved = tuple(f"title {n}" for n in range(MAX_ACCEPTED_TITLES + 1))
    again = restored(PlannerSnapshot(suggested=saved))
    assert again.snapshot().suggested == saved[1:]


def test_a_snapshot_saved_as_an_unordered_set_of_titles_restores_them() -> None:
    saved = {"paused": False, "next_batch": 2, "batches": {}, "suggested": ["add tests"]}
    reviews = planner()
    reviews.restore(PlannerSnapshot.model_validate(saved))
    batch = reviews.open_batch(ReviewJob(commits=("b",), round=0, kind=CommitReview()))
    assert reviews.refusal(batch, "Add tests", ()) == "An earlier review already suggested that."


def test_a_batch_whose_last_task_lands_is_due_at_once() -> None:
    reviews = planner()
    batch = filled(reviews, "2")
    job = reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert job == ReviewJob(commits=("c2",), round=1, kind=BatchReview(batch, reviewed=("2",)))
    assert batch not in reviews.snapshot().batches


def test_a_batch_whose_last_task_ends_unlanded_is_due_at_once() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.landed(state("3", origin="review", batch=batch), "c3", ()) is None
    job = reviews.ended(state("2", status="gave_up", origin="review", batch=batch))
    assert job == ReviewJob(
        commits=("c3",), round=1, kind=BatchReview(batch, reviewed=("3",), missing=("2",))
    )


def test_a_batch_whose_last_unfinished_task_is_removed_is_due_at_once() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    assert reviews.landed(state("2", origin="review", batch=batch), "c2", ()) is None
    job = reviews.removed(state("3", origin="review", batch=batch))
    assert job == ReviewJob(commits=("c2",), round=1, kind=BatchReview(batch, reviewed=("2",)))


def test_a_landing_is_kept_in_the_batchs_snapshot() -> None:
    reviews = planner()
    batch = filled(reviews, "2", "3")
    reviews.landed(state("2", origin="review", batch=batch), "c2", ())
    assert reviews.snapshot().batches[batch] == BatchSnapshot(
        round=1,
        cap=5,
        tasks=("2", "3"),
        finished=frozenset({"2"}),
        commits=("c2",),
        landed=("2",),
        filling=False,
    )


def test_a_restored_planner_numbers_batches_on_from_where_it_was() -> None:
    reviews = busy()
    again = restored(reviews.snapshot())
    job = ReviewJob(commits=("c6",), round=0, kind=CommitReview())
    assert again.open_batch(job) == reviews.open_batch(job) == "batch-4"


def test_a_restored_planner_refuses_and_reviews_as_before() -> None:
    reviews = busy()
    again = restored(reviews.snapshot())
    for each in (reviews, again):
        assert each.refusal("batch-3", "Add tests", ()) is None
        each.added("batch-3", "5")
        each.added("batch-3", "6")
        assert each.refusal("batch-3", "More", ()) is not None
        assert each.refusal("batch-1", "More", ()) is not None
        assert each.review_ended("batch-3") is None
        each.landed(state("5", origin="review", batch="batch-3"), "c5", ())
        assert each.round_of("batch-3") == 1
    assert again.landed(state("6", origin="review", batch="batch-3"), "c6", ()) == reviews.landed(
        state("6", origin="review", batch="batch-3"), "c6", ()
    )
    assert again.snapshot() == reviews.snapshot()


def test_restoring_replaces_what_the_planner_had() -> None:
    reviews = busy()
    reviews.restore(PlannerSnapshot())
    assert reviews.snapshot() == PlannerSnapshot()
    assert not reviews.open_batches
    batch = reviews.open_batch(ReviewJob(commits=("a",), round=0, kind=CommitReview()))
    assert reviews.refusal(batch, "Tidy imports", ()) is None


def test_the_super_review_count_is_kept_apart_from_snapshots() -> None:
    reviews = planner()
    reviews.counts = {SUPER_REVIEW: 1}
    snapshot = reviews.snapshot()
    reviews.super_count = SuperReviewCount(2, "abc", 3, {"a.py": 1})
    reviews.restore(snapshot)
    assert reviews.super_count == SuperReviewCount(2, "abc", 3, {"a.py": 1})


def test_a_commit_review_is_from_review() -> None:
    job = ReviewJob(commits=("abc",), round=0, kind=CommitReview())
    assert job.origin == REVIEW_ORIGIN


@pytest.mark.parametrize("kind", [SuperReview(), KnowledgeReview(), OwnReview("lessons")])
def test_a_whole_review_is_from_super_review(kind: WholeKind) -> None:
    job = ReviewJob(commits=("abc",), round=0, kind=kind)
    assert job.origin == SUPER_REVIEW


def skilled(task_id: str, *skills: str) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt="x", skills=skills), status="completed")


def lookup(*tasks: TaskState) -> Callable[[str], TaskState | None]:
    return {state.id: state for state in tasks}.get


def test_a_review_names_the_skills_of_the_task_it_reviews() -> None:
    job = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
    find = lookup(skilled("1", "python", "application"))
    assert review_skills(job, find) == ("python", "application")


def test_a_batch_review_names_its_tasks_skills_in_task_order_each_once() -> None:
    job = ReviewJob(commits=("c2", "c3"), round=1, kind=BatchReview("batch-1", reviewed=("2", "3")))
    find = lookup(skilled("1", "rust"), skilled("3", "cpp", "python"), skilled("2", "python"))
    assert review_skills(job, find) == ("python", "cpp")


def test_a_task_reviewed_twice_names_its_skills_once() -> None:
    job = ReviewJob(
        commits=("c2", "c3"), round=1, kind=BatchReview("batch-1", reviewed=("3", "2", "3"))
    )
    find = lookup(skilled("2", "python"), skilled("3", "cpp"))
    assert review_skills(job, find) == ("cpp", "python")


def test_review_skills_looks_up_only_the_tasks_reviewed() -> None:
    asked: list[str] = []
    job = ReviewJob(commits=("c2", "c3"), round=1, kind=BatchReview("batch-1", reviewed=("2", "3")))

    def find(task_id: str) -> TaskState | None:
        asked.append(task_id)
        return skilled(task_id, "python")

    assert review_skills(job, find) == ("python",)
    assert asked == ["2", "3"]


def test_a_reviewed_task_no_longer_on_the_board_adds_no_skills_to_its_review() -> None:
    job = ReviewJob(commits=("c2", "c3"), round=1, kind=BatchReview("batch-1", reviewed=("2", "3")))
    assert review_skills(job, lookup(skilled("3", "cpp"))) == ("cpp",)


def test_a_review_whose_reviewed_tasks_are_all_gone_names_no_skills() -> None:
    job = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
    assert review_skills(job, lookup(skilled("2", "python"))) == ()


def test_a_super_review_names_no_skills() -> None:
    job = ReviewJob(commits=("c1",), round=0, kind=SuperReview())
    assert review_skills(job, lookup(skilled("1", "python"))) == ()


def test_the_pause_notice_names_one_round() -> None:
    assert pause_notice(1) == (
        "Review paused after 1 round of review-suggested work;"
        " it resumes when one of your tasks lands."
    )


def test_the_pause_notice_names_several_rounds() -> None:
    assert pause_notice(2) == (
        "Review paused after 2 rounds of review-suggested work;"
        " it resumes when one of your tasks lands."
    )


def reviewing_while(fires: list[bool]) -> ReviewPlanner:
    return ReviewPlanner(ReviewLimits(rounds=1), lambda: fires[-1])


def test_while_no_review_trigger_can_fire_no_commit_is_reviewed() -> None:
    reviews = reviewing_while([False])
    assert reviews.landed(state("1"), "abc123", ()) is None


def test_while_no_review_trigger_can_fire_a_finished_batch_closes_unreviewed_and_unpaused() -> None:
    reviews = reviewing_while([False])
    batch = filled(reviews, "2")
    assert reviews.landed(state("2", origin="review", batch=batch), "c2", ()) is None
    assert reviews.open_batches == ()
    assert not reviews.paused


def test_commits_are_reviewed_again_once_a_review_trigger_can_fire_again() -> None:
    fires = [False]
    reviews = reviewing_while(fires)
    assert reviews.landed(state("4"), "abc123", ()) is None
    fires.append(True)
    assert reviews.landed(state("5"), "def456", ()) is not None


COMMIT_JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))


def finding(finding_id: str, role: str, task: str | None) -> Finding:
    outcome: FindingOutcome = "dismissed" if task is None else "filed"
    return Finding(finding_id, role, "Title", "Body", "normal", outcome=outcome, task=task)


RAISED = ReviewGroup(
    COMMIT_JOB,
    findings=(
        finding("F1", "fit-reviewer", "5"),
        finding("F2", "bugs-reviewer", "5"),
        finding("F3", "logic-reviewer", None),
        finding("F4", "tests-reviewer", "6"),
    ),
)


def batch_job(reviewed: tuple[str, ...], missing: tuple[str, ...] = ()) -> ReviewJob:
    return ReviewJob(
        commits=("c2",), round=1, kind=BatchReview("batch-1", reviewed=reviewed, missing=missing)
    )


def fixing(task_id: str, fixes: str) -> TaskState:
    return state(task_id, batch="batch-1").model_copy(update={"fixes": fixes})


def test_the_roles_raising_a_batchs_findings_are_those_filed_or_merged_into_its_tasks() -> None:
    assert raised_roles(batch_job(("5",)), [RAISED], []) == {"fit-reviewer", "bugs-reviewer"}


def test_a_batch_task_that_landed_nothing_still_counts_its_findings() -> None:
    assert raised_roles(batch_job((), missing=("6",)), [RAISED], []) == {"tests-reviewer"}


def test_a_fix_in_the_batch_takes_the_findings_of_the_task_it_fixes_up_the_chain() -> None:
    tasks = [state("6", batch="batch-1"), fixing("7", "6"), fixing("8", "7")]
    assert raised_roles(batch_job(("8",)), [RAISED], tasks) == {"tests-reviewer"}


def test_a_fix_in_a_cycle_of_fixes_takes_the_findings_of_each_task_in_it_once() -> None:
    tasks = [fixing("6", "8"), fixing("7", "6"), fixing("8", "7")]
    assert raised_roles(batch_job(("8",)), [RAISED], tasks) == {"tests-reviewer"}


def test_a_dismissed_finding_raises_nothing_in_any_batch() -> None:
    assert raised_roles(batch_job(("5", "6")), [RAISED], []) == {
        "fit-reviewer",
        "bugs-reviewer",
        "tests-reviewer",
    }


def test_a_finding_reopened_as_its_proof_failed_after_landing_raises_nothing() -> None:
    reopened = replace(RAISED.findings[1], outcome="reopened")
    group = replace(RAISED, findings=(RAISED.findings[0], reopened, *RAISED.findings[2:]))
    assert raised_roles(batch_job(("5",)), [group], []) == {"fit-reviewer"}


def test_a_commit_review_has_no_roles_raising_its_findings() -> None:
    assert raised_roles(COMMIT_JOB, [RAISED], []) == frozenset()


def batched(task_id: str, batch: str | None) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt="x"), batch=batch)


def test_a_group_is_kept_while_a_task_it_filed_a_finding_into_is_in_an_open_batch() -> None:
    groups = {"batch-1": RAISED}
    assert kept_groups(groups, ("batch-4",), lookup(batched("5", "batch-4")), ()) == groups
    gone = lookup(batched("5", "batch-1"), batched("6", None))
    assert kept_groups(groups, ("batch-4",), gone, ()) == {}


def test_the_groups_kept_are_those_whose_batch_is_still_open() -> None:
    groups = {"batch-1": RAISED, "batch-2": ReviewGroup(COMMIT_JOB)}
    kept = kept_groups(groups, ("batch-2", "batch-3"), lookup(), ())
    assert kept == {"batch-2": ReviewGroup(COMMIT_JOB)}


CLOSED = lookup(batched("5", "batch-1"), batched("6", None))


@pytest.mark.parametrize(
    ("held", "find", "kept"),
    [
        pytest.param((), CLOSED, False, id="no_hold"),
        pytest.param(("5",), CLOSED, True, id="a_hold_waits_on_a_fix_it_filed"),
        pytest.param(("7",), CLOSED, False, id="a_hold_waits_on_another_fix"),
        pytest.param(
            ("7",),
            lookup(fixing("7", "5"), batched("5", "batch-1")),
            True,
            id="a_hold_waits_on_a_fix_of_a_fix_it_filed",
        ),
        pytest.param(
            ("5",), lookup(), True, id="a_hold_waits_on_a_fix_it_filed_that_is_off_the_board"
        ),
    ],
)
def test_a_closed_batchs_group_is_kept_while_a_hold_waits_on_a_fix_it_filed_a_finding_into(
    held: tuple[str, ...], find: Callable[[str], TaskState | None], kept: bool
) -> None:
    groups = {"batch-1": RAISED}
    assert kept_groups(groups, (), find, held) == (groups if kept else {})


FIX_JOB = ReviewJob(commits=("c2",), round=1, kind=BatchReview("batch-3", reviewed=("5",)))


@pytest.mark.parametrize(
    ("runnable", "live", "held", "kept"),
    [
        pytest.param((), (), (), False, id="batch_closed_and_unreferenced"),
        pytest.param((), ("batch-2",), (), True, id="booked_into_a_live_batch"),
        pytest.param((), (), ("batch-3",), True, id="reviews_a_held_fixs_batch"),
        pytest.param(("6",), (), (), True, id="could_run_so_booking_keeps_it_from_running_again"),
    ],
)
def test_a_booking_is_kept_while_its_batch_lives_a_hold_needs_it_or_its_task_could_run(
    runnable: tuple[str, ...], live: tuple[str, ...], held: tuple[str, ...], kept: bool
) -> None:
    bookings = kept_bookings({"6": "batch-2"}, {"6": FIX_JOB}, runnable, live, held)
    assert bookings == (frozenset({"6"}) if kept else frozenset())


def test_a_booking_without_a_job_is_kept_only_while_its_batch_lives_or_its_task_could_run() -> None:
    bookings = kept_bookings({"6": "batch-2", "7": "batch-3"}, {}, ("7",), (), ("batch-3",))
    assert bookings == frozenset({"7"})


@pytest.mark.parametrize(
    ("filling", "groups", "finished", "picked"),
    [
        pytest.param(True, (), True, True, id="filling_ungrouped_and_finished"),
        pytest.param(False, (), True, False, id="batch_no_longer_filling"),
        pytest.param(True, ("batch-2",), True, False, id="batch_has_a_group"),
        pytest.param(True, (), False, False, id="review_not_finished"),
    ],
)
def test_a_booking_is_found_finished_only_when_filling_ungrouped_and_its_review_finished(
    filling: bool, groups: tuple[str, ...], finished: bool, picked: bool
) -> None:
    bookings = find_finished_bookings(
        {"6": "batch-2"}, groups, lambda batch: filling, lambda task: finished
    )
    assert bookings == ({"batch-2": "6"} if picked else {})


def test_the_tasks_that_could_run_are_those_not_done_for_good() -> None:
    statuses: tuple[TaskStatus, ...] = (
        "completed",
        "gave_up",
        "unverified",
        "cancelled",
        "error",
        "pending",
        "running",
        "verifying",
        "draft",
    )
    tasks = [state(str(i), status) for i, status in enumerate(statuses)]
    assert runnable_tasks(tasks) == {"3", "4", "5", "6", "7", "8"}
