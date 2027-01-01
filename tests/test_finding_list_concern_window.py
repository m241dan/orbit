from datetime import UTC, datetime, timedelta

from orbit.agent.domain.finding_list import FindingQuery, SessionTasks, word_finding_page
from orbit.agent.domain.reviews import (
    CommitReview,
    Concern,
    ReviewJob,
    list_findings_by_task,
    start_review_group,
)
from orbit.protocol import PLANNER_ORIGIN, REVIEW_ORIGIN, FindingState, TaskSpec, TaskState

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return START + timedelta(minutes=minutes)


def coder_with_concern(task_id: str, commit: str, started: int = 1, ended: int = 2) -> TaskState:
    job = ReviewJob(
        commits=(commit,),
        round=1,
        kind=CommitReview(
            reviewed=(task_id,), concerns=(Concern(task_id, "retries aren't bounded"),)
        ),
    )
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt=f"Land {task_id}"),
        status="completed",
        origin=PLANNER_ORIGIN,
        commit=commit,
        started_at=at(started),
        ended_at=at(ended),
        findings=list_findings_by_task(start_review_group(job))[task_id],
    )


def lens_review(task_id: str, kind: str | None, reviewed: str, started: int = 5) -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt="Review it", role="tests-reviewer"),
        status="completed",
        origin=REVIEW_ORIGIN,
        reviewed=(reviewed,),
        findings=(FindingState(id="F1", title="Title F1", lens="tests", kind=kind),),
        started_at=at(started),
    )


def page_of(*tasks: TaskState, cutoff: int | None = None) -> str:
    session: SessionTasks = ("s", tasks)
    since = None if cutoff is None else "0123abc"
    landed = None if cutoff is None else at(cutoff)
    return word_finding_page((session,), FindingQuery(None, since, 1), "every_session", landed)


def entry_lines(page: str) -> list[str]:
    return [line for line in page.splitlines() if line.startswith("s · task ")]


def test_a_concern_of_a_coder_running_at_the_cutoff_is_listed_and_counted() -> None:
    page = page_of(coder_with_concern("1", "abcdef1234", started=5, ended=20), cutoff=10)
    assert page.startswith("Planned commits: 1\n")
    assert "\nCoders' concerns: 1\n\n" in page
    assert entry_lines(page) == [
        "s · task 1 · F1 · retries aren't bounded · coder · no kind · undecided · commit abcdef1"
    ]


def test_a_concern_of_a_coder_that_ended_before_the_cutoff_is_left_out() -> None:
    page = page_of(coder_with_concern("1", "abcdef1234", started=5, ended=8), cutoff=10)
    assert "\nCoders' concerns: 0\n\n" in page
    assert entry_lines(page) == []


def test_a_review_after_the_cutoff_lists_its_lens_finding_beside_the_concern() -> None:
    page = page_of(
        coder_with_concern("1", "abcdef1234", started=5, ended=20),
        lens_review("2", "weak_test", reviewed="1", started=21),
        cutoff=10,
    )
    assert "\nweak_test: 1 (1.00 per planned commit)\n" in page
    assert "\nCoders' concerns: 1\n\n" in page
    assert [line.split(" · ")[1] for line in entry_lines(page)] == ["task 2", "task 1"]


def test_a_concern_sorts_by_its_coders_end_among_the_reviews_starts() -> None:
    page = page_of(
        lens_review("2", "weak_test", reviewed="1", started=10),
        coder_with_concern("1", "abcdef1234", started=1, ended=15),
        lens_review("3", "weak_test", reviewed="1", started=20),
    )
    assert [line.split(" · ")[1] for line in entry_lines(page)] == ["task 3", "task 1", "task 2"]
