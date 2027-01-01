from dataclasses import replace

from orbit.agent.application.finding_details import FindingDetails
from orbit.agent.domain.reviews import CommitReview, Finding, ReviewGroup, ReviewJob
from tests.agent_fakes import FakeStore

JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))


def reported(finding_id: str, task_id: str) -> Finding:
    found = Finding(
        id=finding_id, role="bugs-reviewer", title="Crash", body="Why.", severity="normal"
    )
    return replace(found, reported_in=task_id)


async def test_a_failed_save_is_retried_after_its_batchs_group_is_pruned() -> None:
    store = FakeStore()
    details = FindingDetails(store, lambda: "s1")
    store.finding_details_failure = "database is locked"

    await details.keep({"batch-1": ReviewGroup(job=JOB, findings=(reported("F1", "2"),))})
    store.finding_details_failure = None
    await details.keep({"batch-2": ReviewGroup(job=JOB, findings=(reported("F1", "5"),))})

    assert ("s1", "2", "F1") in store.finding_details
