from datetime import UTC, datetime

from orbit.agent.domain.finding_list import FindingQuery, SessionTasks, word_finding_page
from orbit.agent.domain.reviews import (
    CommitReview,
    Concern,
    ReviewJob,
    list_findings_by_task,
    start_review_group,
)
from orbit.protocol import PLANNER_ORIGIN, TaskSpec, TaskState

STARTED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
ENDED = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
CODER_COMMIT = "abcdef1234567890"


def list_session_with_a_concern() -> SessionTasks:
    job = ReviewJob(
        commits=(CODER_COMMIT,),
        round=1,
        kind=CommitReview(reviewed=("1",), concerns=(Concern("1", "retries aren't bounded"),)),
    )
    findings = list_findings_by_task(start_review_group(job))["1"]
    coder = TaskState(
        id="1",
        task=TaskSpec(prompt="Land it"),
        status="completed",
        origin=PLANNER_ORIGIN,
        commit=CODER_COMMIT,
        started_at=STARTED,
        ended_at=ENDED,
        findings=findings,
    )
    return ("s-1", (coder,))


def word_page() -> str:
    return word_finding_page(
        (list_session_with_a_concern(),), FindingQuery(None, None, 1), "every_session", None
    )


def test_a_coders_concern_is_not_counted_as_reported_before_kinds_were_kept() -> None:
    assert "No kind (reported before kinds were kept): 1" not in word_page()


def test_a_coders_concern_names_the_commit_of_the_task_it_was_raised_on() -> None:
    entry = next(line for line in word_page().splitlines() if "retries aren't bounded" in line)
    assert "commit —" not in entry
