import pytest

from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import FindingHold, FixReview
from orbit.agent.domain.reviews import (
    BatchReview,
    BatchSnapshot,
    CommitReview,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewJob,
    ReviewTemplate,
)
from orbit.protocol import BUGS_REVIEWER, CODER, TaskSpec, TaskState, TaskStatus
from tests.agent_fakes import (
    LINT,
    FakeStore,
    FakeTree,
    board_of,
    checking,
    holds_of,
    lane_of,
    session_for,
)
from tests.merge_hold_helpers import SetSteps

TESTS = "tests-reviewer"
CHECKED = FindingHold(BUGS_REVIEWER, "c1", "Fix the crash", "4", "batch-2")
UNCHECKED = FindingHold(TESTS, "c1", "Add the test", "6", "batch-7")
UNCHECKED_LEFT = FindingHold(TESTS, "c1", "Add the test", "6", None)
FIX_REVIEW = ReviewJob(commits=("c2",), round=1, kind=BatchReview("batch-2", reviewed=("4",)))
COMMIT_REVIEW = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))


def task(task_id: str, role: str, status: TaskStatus) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=f"Task {task_id}", role=role), status=status)


BOARD = (
    task("1", CODER, "completed"),
    task("2", "reviewer", "completed"),
    task("3", "reviewer", "cancelled"),
    task("4", CODER, "completed"),
    task("5", BUGS_REVIEWER, "completed"),
    task("6", CODER, "completed"),
    task("7", CODER, "completed"),
)
BOOKED = LaneSnapshot(
    planner=PlannerSnapshot(next_batch=8),
    jobs={"2": COMMIT_REVIEW, "3": COMMIT_REVIEW, "5": FIX_REVIEW},
    batches={"2": "batch-1", "3": "batch-1", "5": "batch-3"},
)


async def held_lane(*holds: FindingHold) -> tuple[WorkspaceHost, ReviewLane]:
    store = FakeStore()
    store.holds = holds
    verification = checking((LINT,), SetSteps())
    session, _, _ = session_for(
        tree=FakeTree(), review=True, verification=verification, store=store
    )
    restored = holds_of(session)
    assert restored is not None
    await restored.restore()
    board_of(session).restore(BOARD)
    lane = lane_of(session)
    lane.load(BOOKED)
    await lane.ended(board_of(session).get("7"))
    return session, lane


async def test_a_closed_batchs_reviews_done_for_good_are_forgotten_but_those_cut_short_kept() -> (
    None
):
    session, lane = await held_lane()
    snapshot = lane.snapshot()
    await session.close()
    assert snapshot.batches == {"3": "batch-1"}
    assert snapshot.jobs == {"3": COMMIT_REVIEW}


async def test_a_review_of_a_live_holds_fix_is_kept_and_an_unreviewed_fix_still_flagged() -> None:
    session, lane = await held_lane(CHECKED, UNCHECKED)
    snapshot = lane.snapshot()
    holds = holds_of(session)
    await session.close()
    assert snapshot.batches == {"3": "batch-1", "5": "batch-3"}
    assert snapshot.jobs == {"3": COMMIT_REVIEW, "5": FIX_REVIEW}
    assert holds is not None and holds.checking == (CHECKED,)
    assert holds.holds == (CHECKED, UNCHECKED_LEFT)


JOB_ONLY_REVIEW = ReviewJob(commits=("c3",), round=0, kind=CommitReview(reviewed=("4",)))
PARTLY_BOOKED = LaneSnapshot(
    planner=PlannerSnapshot(next_batch=8),
    jobs={"3": COMMIT_REVIEW, "5": JOB_ONLY_REVIEW},
    batches={"2": "batch-1", "3": "batch-1"},
    templates={"2": ReviewTemplate("Review {commit}.", {"commit": "c1"})},
)


async def test_a_lane_saves_bookings_with_only_a_job_or_only_a_batch_as_it_loaded_them() -> None:
    session, _, _ = session_for(tree=FakeTree(), review=True)
    lane = lane_of(session)
    lane.load(PARTLY_BOOKED)
    snapshot = lane.snapshot()
    await session.close()
    assert snapshot == PARTLY_BOOKED


async def test_pruning_forgets_a_job_without_a_batch_and_a_closed_batch_without_a_job() -> None:
    session, _, _ = session_for(tree=FakeTree(), review=True)
    board_of(session).restore(BOARD)
    lane = lane_of(session)
    lane.load(PARTLY_BOOKED)
    await lane.ended(board_of(session).get("7"))
    snapshot = lane.snapshot()
    await session.close()
    assert (snapshot.jobs, snapshot.batches) == ({"3": COMMIT_REVIEW}, {"3": "batch-1"})
    assert snapshot.templates == PARTLY_BOOKED.templates


BATCH_ONLY = LaneSnapshot(
    planner=PlannerSnapshot(next_batch=2, batches={"batch-1": BatchSnapshot(round=0, cap=5)}),
    batches={"2": "batch-1"},
)


async def test_removing_a_review_with_a_batch_but_no_job_ends_its_batch_and_forgets_it() -> None:
    session, _, _ = session_for(tree=FakeTree(), review=True)
    board = board_of(session)
    board.restore((task("1", CODER, "completed"), task("2", "reviewer", "pending")))
    lane = lane_of(session)
    lane.load(BATCH_ONLY)
    removed = board.get("2")
    board.remove("2")
    await lane.removed("2", removed)
    snapshot = lane.snapshot()
    await session.close()
    assert (snapshot.planner.batches, snapshot.batches) == ({}, {})


JOB_ONLY_TEMPLATED = LaneSnapshot(
    planner=PlannerSnapshot(next_batch=2),
    jobs={"2": JOB_ONLY_REVIEW},
    templates={"2": ReviewTemplate("Review {commit}.", {"commit": "c3"})},
)


async def removed_job_only_lane() -> tuple[WorkspaceHost, ReviewLane]:
    session, _, _ = session_for(tree=FakeTree(), review=True)
    board = board_of(session)
    board.restore((task("1", CODER, "completed"), task("2", "reviewer", "pending")))
    lane = lane_of(session)
    lane.load(JOB_ONLY_TEMPLATED)
    removed = board.get("2")
    board.remove("2")
    await lane.removed("2", removed)
    return session, lane


async def test_removing_a_review_with_a_job_but_no_batch_forgets_its_template() -> None:
    session, lane = await removed_job_only_lane()
    snapshot = lane.snapshot()
    await session.close()
    assert snapshot.templates == {}


async def test_a_removed_review_with_a_job_but_no_batch_is_forgotten_by_pruning() -> None:
    session, lane = await removed_job_only_lane()
    await lane.ended(board_of(session).get("1"))
    snapshot = lane.snapshot()
    await session.close()
    assert (snapshot.jobs, snapshot.batches, snapshot.templates) == ({}, {}, {})


BATCH_ONLY_BESIDE_A_FIX_REVIEW = LaneSnapshot(
    planner=BATCH_ONLY.planner,
    jobs={"3": FIX_REVIEW},
    batches={"2": "batch-1", "3": "batch-1"},
)


async def end_batch_only_review(
    snapshot: LaneSnapshot, monkeypatch: pytest.MonkeyPatch
) -> tuple[LaneSnapshot, list[FixReview]]:
    verification = checking((LINT,), SetSteps())
    session, _, _ = session_for(tree=FakeTree(), review=True, verification=verification)
    holds = holds_of(session)
    assert holds is not None
    heard: list[FixReview] = []

    async def hear_fix_review(review: FixReview) -> None:
        heard.append(review)

    monkeypatch.setattr(holds, "hear_fix_review", hear_fix_review)
    await holds.restore()
    board = board_of(session)
    board.restore((task("2", "reviewer", "completed"), task("3", BUGS_REVIEWER, "completed")))
    lane = lane_of(session)
    lane.load(snapshot)
    await lane.ended(board.get("2"))
    ended = lane.snapshot()
    await session.close()
    return ended, heard


async def test_a_review_with_a_batch_but_no_job_ending_closes_its_batch_hearing_no_fix_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot, heard = await end_batch_only_review(BATCH_ONLY, monkeypatch)
    assert snapshot.planner.batches == {}
    assert heard == []


async def test_a_batch_closing_hears_the_fix_review_of_a_member_with_a_job_past_one_without(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot, heard = await end_batch_only_review(BATCH_ONLY_BESIDE_A_FIX_REVIEW, monkeypatch)
    assert snapshot.planner.batches == {}
    assert heard == [FixReview("batch-2", frozenset({"reviewer", BUGS_REVIEWER}))]
