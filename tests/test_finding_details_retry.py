from dataclasses import replace

from orbit.agent.application.finding_details import FindingDetails
from orbit.agent.domain.reviews import CommitReview, Finding, ReviewGroup, ReviewJob
from tests.agent_fakes import FakeStore

JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
REPORTED = replace(
    Finding(id="F1", role="bugs-reviewer", title="Crash", body="Why.", severity="normal"),
    reported_in="2",
)
LOCKED = "database is locked"


def group_of(batch: str, *findings: Finding) -> dict[str, ReviewGroup]:
    return {batch: ReviewGroup(job=JOB, findings=findings)}


async def test_a_failed_save_is_retried_with_the_next_groups_once_its_group_is_gone() -> None:
    store = FakeStore()
    details = FindingDetails(store, lambda: "s1")
    store.finding_details_failure = LOCKED

    await details.keep(group_of("batch-1", REPORTED))
    store.finding_details_failure = None
    await details.keep(group_of("batch-2", replace(REPORTED, reported_in="5")))

    assert sorted(store.finding_details) == [("s1", "2", "F1"), ("s1", "5", "F1")]


async def test_a_successful_retry_leaves_nothing_to_write_at_the_next_keep() -> None:
    store = FakeStore()
    details = FindingDetails(store, lambda: "s1")
    store.finding_details_failure = LOCKED

    await details.keep(group_of("batch-1", REPORTED))
    store.finding_details_failure = None
    await details.keep(group_of("batch-2", replace(REPORTED, reported_in="5")))
    await details.keep(group_of("batch-2", replace(REPORTED, reported_in="5")))

    assert [[d.task_id for d in write] for write in store.finding_detail_writes] == [["2", "5"]]


async def test_a_changed_note_whose_save_failed_is_saved_at_a_keep_with_no_groups() -> None:
    store = FakeStore()
    details = FindingDetails(store, lambda: "s1")
    await details.keep(group_of("batch-1", REPORTED))
    store.finding_details_failure = LOCKED

    await details.keep(group_of("batch-1", replace(REPORTED, proof="unproven", proof_note="No.")))
    store.finding_details_failure = None
    await details.keep({})

    assert store.finding_details[("s1", "2", "F1")].note == "No."
