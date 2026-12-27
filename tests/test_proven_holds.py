from dataclasses import replace

from orbit.agent.domain.merge_holds import (
    AnyHold,
    FindingHold,
    word_finding_resumed,
    word_unchecked,
)
from orbit.agent.domain.reviews import (
    BatchReview,
    BatchSnapshot,
    CommitReview,
    Finding,
    FindingOutcome,
    LaneSnapshot,
    OwnFinding,
    PlannerSnapshot,
    ReviewGroup,
    ReviewJob,
)
from orbit.protocol import BUGS_REVIEWER, CODER, REVIEWER, TaskSpec, TaskState, TaskStatus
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
from tests.merge_hold_helpers import Seen, SetSteps
from tests.waiting import eventually

PROVEN = FindingHold(BUGS_REVIEWER, "c1", "Fix the crash", "4", "batch-2", proof="proven")
UNCHECKED = replace(PROVEN, batch=None)
COMMIT_REVIEW = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
FIX_REVIEW = ReviewJob(commits=("c2",), round=1, kind=BatchReview("batch-2", reviewed=("4",)))
CRASH = Finding(
    id="F1",
    role=BUGS_REVIEWER,
    title="Crash on empty input",
    body="Why.",
    severity="blocking",
    outcome="filed",
    task="4",
    proof="proven",
)


def task(task_id: str, role: str, status: TaskStatus) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=f"Task {task_id}", role=role), status=status)


def fix_reviewed(outcome: FindingOutcome, lens: TaskStatus = "completed") -> LaneSnapshot:
    """A lane whose batch review of fix task 4 has its lens task 5 ended as ``lens`` and its merge
    pass task 6 still to end, with the blocking finding the fix is for at ``outcome``."""
    raised = ReviewGroup(COMMIT_REVIEW, findings=(replace(CRASH, outcome=outcome),))
    own = (OwnFinding("5", "batch-0", "F1"),) if lens == "completed" else ()
    reviewing = ReviewGroup(FIX_REVIEW, ("5",), ("5",), stage="merging", merges=("6",), own=own)
    return LaneSnapshot(
        planner=PlannerSnapshot(next_batch=4, batches={"batch-3": BatchSnapshot(round=1, cap=5)}),
        jobs={"5": FIX_REVIEW, "6": FIX_REVIEW},
        batches={"5": "batch-3", "6": "batch-3"},
        groups={"batch-0": raised, "batch-3": reviewing},
    )


async def end_fix_review(
    snapshot: LaneSnapshot, hold: FindingHold, lens: TaskStatus = "completed"
) -> tuple[tuple[AnyHold, ...], list[str]]:
    store = FakeStore()
    store.holds = (hold,)
    verification = checking((LINT,), SetSteps())
    session, _, _ = session_for(
        tree=FakeTree(), review=True, verification=verification, store=store
    )
    seen = Seen(session)
    held = holds_of(session)
    assert held is not None
    await held.restore()
    board = board_of(session)
    board.restore(
        (
            task("1", CODER, "completed"),
            task("4", CODER, "completed"),
            task("5", BUGS_REVIEWER, lens),
            task("6", REVIEWER, "completed"),
        )
    )
    lane = lane_of(session)
    lane.load(snapshot)
    await lane.ended(board.get("6"))
    holds = held.holds
    await eventually(lambda: len(seen.notices()) == 1)
    seen.close()
    await session.close()
    return holds, seen.notices()


async def test_a_proven_hold_its_lens_verified_lifts_with_the_resumed_notice() -> None:
    holds, notices = await end_fix_review(fix_reviewed("verified"), PROVEN)
    assert holds == ()
    assert notices == [word_finding_resumed(BUGS_REVIEWER)]


async def test_a_proven_hold_its_lens_reopened_stays_held_unchecked() -> None:
    holds, notices = await end_fix_review(fix_reviewed("reopened"), PROVEN)
    assert holds == (UNCHECKED,)
    assert notices == [word_unchecked(BUGS_REVIEWER)]


async def test_a_proven_hold_whose_lens_failed_without_a_verdict_stays_held_unchecked() -> None:
    holds, notices = await end_fix_review(fix_reviewed("fixed", "error"), PROVEN, "error")
    assert holds == (UNCHECKED,)
    assert notices == [word_unchecked(BUGS_REVIEWER)]


async def test_a_hold_proving_didnt_run_for_lifts_on_its_lens_completing_as_before() -> None:
    hold = replace(PROVEN, proof="none")
    holds, notices = await end_fix_review(fix_reviewed("reopened"), hold)
    assert holds == ()
    assert notices == [word_finding_resumed(BUGS_REVIEWER)]
