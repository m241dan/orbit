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


def coder_with_concern(task_id: str, commit: str) -> TaskState:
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
        started_at=at(1),
        ended_at=at(2),
        findings=list_findings_by_task(start_review_group(job))[task_id],
    )


def lens_review(task_id: str, kind: str | None, reviewed: str) -> TaskState:
    return TaskState(
        id=task_id,
        task=TaskSpec(prompt="Review it", role="tests-reviewer"),
        status="completed",
        origin=REVIEW_ORIGIN,
        reviewed=(reviewed,),
        findings=(FindingState(id="F1", title="Title F1", lens="tests", kind=kind),),
        started_at=at(5),
    )


def page_of(*tasks: TaskState) -> str:
    session: SessionTasks = ("s", tasks)
    return word_finding_page((session,), FindingQuery(None, None, 1), "every_session", None)


def test_a_coders_concern_is_counted_on_its_own_line_not_as_unkinded() -> None:
    page = page_of(coder_with_concern("1", "abcdef1234"))
    assert "\nNo kind (reported before kinds were kept): 0\nCoders' concerns: 1\n\n" in page


def test_an_old_unkinded_finding_is_counted_beside_a_concern() -> None:
    page = page_of(coder_with_concern("1", "abcdef1234"), lens_review("2", None, reviewed="1"))
    assert "\nNo kind (reported before kinds were kept): 1\nCoders' concerns: 1\n\n" in page


def test_a_concern_names_the_commit_of_the_task_it_was_raised_on() -> None:
    page = page_of(coder_with_concern("1", "abcdef1234"))
    assert (
        "s · task 1 · F1 · retries aren't bounded · coder · no kind · undecided · commit abcdef1"
        in page
    )
