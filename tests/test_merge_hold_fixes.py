"""Fixes while merges are held, in a session: the commits of tasks waiting to merge aren't the
work a fix fixes, so a fix whose work was put aside gives up though they wait in the tree, and
one whose work is still there runs."""

from collections.abc import Collection
from typing import Literal

from orbit.agent import WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.endings import WORK_GONE
from orbit.agent.domain.merge_holds import Hold
from orbit.protocol import TurnEndReason
from tests.agent_fakes import (
    LINT,
    Call,
    FakeStore,
    board_of,
    checking,
    claims_done,
    keeps_claiming,
    session_for,
    start,
    work_lane_of,
)
from tests.merge_hold_helpers import (
    FAILED,
    NO_REVIEW,
    STRESS,
    LandingTree,
    Seen,
    SetSteps,
    parts_of,
)
from tests.waiting import eventually

Leaving = Literal["put_aside", "kept"]
"""What becomes of a failed task's work before its fix runs."""

KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)


class AheadTree(LandingTree):
    """A tree whose commits the base lacks are those since its base, as it says whether it
    holds work."""

    async def holds_work(self, waiting: Collection[str]) -> bool:
        commits = await self.list_commits(self.base, await self.head())
        self.ahead = [commit.subject for commit in commits]
        return await super().holds_work(waiting)


def held_session(tree: AheadTree, third: Leaving) -> WorkspaceHost:
    """A session restoring the hold :data:`KEPT` over ``tree``, whose first two tasks pass
    and wait, and whose third fails its checks once, leaving its work as ``third`` says, and
    is fixed."""

    async def ends(call: Call) -> TurnEndReason:
        reason = await keeps_claiming(call)
        if third == "put_aside":  # As if a task between it and its fix put its work aside.
            tree.holding = False
        return reason

    store = FakeStore()
    store.holds = (KEPT,)
    steps = SetSteps(stress=[True])
    steps.task_results = [True, True, False, False]
    session, _, _ = session_for(
        claims_done,
        claims_done,
        ends,
        claims_done,
        verification=checking((LINT,), steps),
        sets=(STRESS,),
        tree=tree,
        store=store,
        triggers=NO_REVIEW,
        limits=Limits(max_attempts=1),
    )
    return session


async def run_to_fix(session: WorkspaceHost) -> None:
    """Run the three tasks once the hold is restored, until the third's fix has ended."""
    seen = Seen(session)
    _, holds = parts_of(session)
    await eventually(lambda: holds.held)
    await start(session, "Add A.", "Add B.", "Add C.")
    await eventually(lambda: has_ended(session, "4"))
    seen.close()


def has_ended(session: WorkspaceHost, task_id: str) -> bool:
    """Whether task ``task_id`` is on the session's board, given up or completed."""
    state = board_of(session).find(task_id)
    return state is not None and state.status in ("gave_up", "completed")


def waiting(session: WorkspaceHost) -> tuple[str, ...]:
    lane = work_lane_of(session)
    assert lane is not None
    return lane.waiting_to_merge


async def test_a_fix_gives_up_when_only_waiting_tasks_commits_are_left_in_the_tree() -> None:
    session = held_session(AheadTree(), "put_aside")
    await run_to_fix(session)
    fix = board_of(session).get("4")
    await session.close()
    assert waiting(session) == ("1", "2")
    assert board_of(session).get("3").status == "unverified"
    assert (fix.status, fix.reason) == ("gave_up", f"Gave up: {WORK_GONE}")


async def test_a_fix_runs_when_its_work_is_beside_waiting_tasks_commits() -> None:
    session = held_session(AheadTree(), "kept")
    await run_to_fix(session)
    await session.close()
    assert board_of(session).get("4").status == "completed"
