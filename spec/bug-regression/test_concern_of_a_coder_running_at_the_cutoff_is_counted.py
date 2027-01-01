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

CUTOFF = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
STARTED = datetime(2026, 12, 1, 9, 50, tzinfo=UTC)
ENDED = datetime(2026, 12, 1, 10, 10, tzinfo=UTC)
CODER_COMMIT = "abcdef1234567890"


def list_session_with_a_concern() -> SessionTasks:
    job = ReviewJob(
        commits=(CODER_COMMIT,),
        round=1,
        kind=CommitReview(reviewed=("1",), concerns=(Concern("1", "retries aren't bounded"),)),
    )
    coder = TaskState(
        id="1",
        task=TaskSpec(prompt="Land it"),
        status="completed",
        origin=PLANNER_ORIGIN,
        commit=CODER_COMMIT,
        started_at=STARTED,
        ended_at=ENDED,
        findings=list_findings_by_task(start_review_group(job))["1"],
    )
    return ("s-1", (coder,))


def test_a_concern_of_a_coder_that_started_before_the_cutoff_and_landed_after_is_counted() -> None:
    page = word_finding_page(
        (list_session_with_a_concern(),),
        FindingQuery(None, "0123abc", 1),
        "every_session",
        CUTOFF,
    )
    assert "Planned commits: 1\n" in page
    assert "Coders' concerns: 1" in page
