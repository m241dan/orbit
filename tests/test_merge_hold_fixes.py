"""Fixes while merges are held, in a session: the commits of other tasks, waiting to merge or
left in the tree unmerged as a released landing conflicted, aren't the work a fix fixes, so a fix
whose work was put aside gives up though they're in the tree; one whose work is still there, as
changes or as the commit of a task in its chain of fixes after its recheck failed on a rebase,
runs."""

from typing import Literal

from orbit.agent.application.ports import Merge
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.endings import WORK_GONE
from orbit.agent.domain.merge_holds import Hold
from orbit.protocol import TurnEndReason
from tests.agent_fakes import (
    LINT,
    Call,
    FakeStore,
    Script,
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


def put_work_aside(tree: LandingTree) -> None:
    """Leave ``tree`` without changes, as if a task between a failed one and its fix put its
    work aside."""
    tree.holding = False


def commit_work_as_it_lands(tree: LandingTree) -> None:
    """Have ``tree`` hold only commits, every task's work committed as it lands, leaving the
    tree clean."""
    tree.holding = False


def puts_work_aside(tree: LandingTree) -> Script:
    """An agent that keeps claiming its task done, then puts its work in ``tree`` aside."""

    async def script(call: Call) -> TurnEndReason:
        reason = await keeps_claiming(call)
        put_work_aside(tree)
        return reason

    return script


def tasks_committed(tree: LandingTree) -> list[str]:
    """What each of ``tree``'s commits was made for, in order: its task's prompt, or the task
    it fixes."""
    return [message.splitlines()[-1] for message in tree.commits]


def held_session(tree: LandingTree, third: Leaving) -> WorkspaceHost:
    """A session restoring the hold :data:`KEPT` over ``tree``, whose first two tasks pass
    and wait, and whose third fails its checks once, leaving its work as ``third`` says, and
    is fixed."""

    async def ends(call: Call) -> TurnEndReason:
        reason = await keeps_claiming(call)
        if third == "put_aside":
            put_work_aside(tree)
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
    session = held_session(LandingTree(), "put_aside")
    await run_to_fix(session)
    fix = board_of(session).get("4")
    await session.close()
    assert waiting(session) == ("1", "2")
    assert board_of(session).get("3").status == "unverified"
    assert (fix.status, fix.reason) == ("gave_up", f"Gave up: {WORK_GONE}")


async def test_a_fix_runs_when_its_work_is_beside_waiting_tasks_commits() -> None:
    session = held_session(LandingTree(), "kept")
    await run_to_fix(session)
    await session.close()
    assert board_of(session).get("4").status == "completed"


CONFLICT = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")


def released_session(tree: LandingTree, *scripts: Script, results: list[bool]) -> WorkspaceHost:
    """A session restoring the hold :data:`KEPT` over ``tree``, whose stress set passes when
    run, its agents playing ``scripts`` and its task checks coming out as ``results``."""
    store = FakeStore()
    store.holds = (KEPT,)
    steps = SetSteps(stress=[True])
    steps.task_results = results
    session, _, _ = session_for(
        *scripts,
        verification=checking((LINT,), steps),
        sets=(STRESS,),
        tree=tree,
        store=store,
        triggers=NO_REVIEW,
        limits=Limits(max_attempts=1),
    )
    return session


async def run_released(session: WorkspaceHost) -> None:
    """Have the first two tasks wait under the hold, then lift it, their landing coming back
    unmerged, so their commits stay in the tree though they no longer wait, then run a third
    until its fix has ended."""
    seen = Seen(session)
    sets, holds = parts_of(session)
    await eventually(lambda: holds.held)
    await start(session, "Add A.", "Add B.")
    await eventually(lambda: waiting(session) == ("1", "2"))
    sets.run("stress", "nightly")
    await eventually(lambda: waiting(session) == () and not holds.held)
    await start(session, "Add C.")
    await eventually(lambda: has_ended(session, "4"))
    seen.close()


async def test_a_fix_gives_up_when_only_unmerged_tasks_commits_are_left_in_the_tree() -> None:
    tree = LandingTree(CONFLICT)

    session = released_session(
        tree,
        claims_done,
        claims_done,
        puts_work_aside(tree),
        claims_done,
        results=[True, True, False, False],
    )
    await run_released(session)
    fix = board_of(session).get("4")
    await session.close()
    assert board_of(session).get("3").status == "unverified"
    assert (fix.status, fix.reason) == ("gave_up", f"Gave up: {WORK_GONE}")


async def test_a_fix_runs_when_its_tasks_commit_failed_its_recheck_above_unmerged_ones() -> None:
    tree = LandingTree(CONFLICT, Merge("rebased"))
    commit_work_as_it_lands(tree)
    session = released_session(
        tree, claims_done, claims_done, claims_done, claims_done, results=[True, True, True, False]
    )
    await run_released(session)
    fix = board_of(session).get("4")
    await session.close()
    assert tasks_committed(tree) == ["Add A.", "Add B.", "Add C.", "Fixes task 3."]
    assert fix.status == "completed"


def unheld_session(tree: LandingTree, *scripts: Script, results: list[bool]) -> WorkspaceHost:
    """A session over ``tree`` with no hold, its agents playing ``scripts`` and its task checks
    coming out as ``results``."""
    steps = SetSteps()
    steps.task_results = results
    session, _, _ = session_for(
        *scripts,
        verification=checking((LINT,), steps),
        tree=tree,
        triggers=NO_REVIEW,
        limits=Limits(max_attempts=1),
    )
    return session


async def run_until_ended(session: WorkspaceHost, task_id: str, *prompts: str) -> None:
    """Run ``prompts`` until task ``task_id`` has ended."""
    await start(session, *prompts)
    await eventually(lambda: has_ended(session, task_id))


async def test_a_second_fix_runs_when_the_first_left_its_roots_commit_as_the_work() -> None:
    tree = LandingTree(Merge("rebased"))
    commit_work_as_it_lands(tree)
    session = unheld_session(
        tree, claims_done, keeps_claiming, claims_done, results=[True, False, False, False]
    )
    await run_until_ended(session, "3", "Add C.")
    board = board_of(session)
    await session.close()
    assert (board.get("2").fixes, board.get("3").fixes) == ("1", "2")
    assert tasks_committed(tree) == ["Add C.", "Fixes task 2."]
    assert board.get("3").status == "completed"


async def test_a_fix_of_a_fix_runs_when_the_fixed_fixs_commit_failed_its_recheck() -> None:
    tree = LandingTree(Merge("rebased"))

    async def commits(call: Call) -> TurnEndReason:
        reason = await claims_done(call)
        commit_work_as_it_lands(tree)
        return reason

    session = unheld_session(
        tree, keeps_claiming, commits, claims_done, results=[False, False, True, False]
    )
    await run_until_ended(session, "3", "Add C.")
    board = board_of(session)
    await session.close()
    assert tasks_committed(tree) == ["Fixes task 1.", "Fixes task 2."]
    assert board.get("3").fixes == "2"
    assert board.get("3").status == "completed"


async def test_a_second_fix_gives_up_when_only_commits_outside_its_chain_are_left() -> None:
    tree = LandingTree(CONFLICT)

    session = unheld_session(
        tree,
        claims_done,
        keeps_claiming,
        puts_work_aside(tree),
        claims_done,
        results=[True, False, False, False, False],
    )
    await run_until_ended(session, "4", "Add A.", "Add C.")
    fix = board_of(session).get("4")
    await session.close()
    assert tasks_committed(tree) == ["Add A."]
    assert fix.fixes == "3"
    assert (fix.status, fix.reason) == ("gave_up", f"Gave up: {WORK_GONE}")


async def test_a_second_fix_gives_up_when_another_tasks_fix_of_the_same_check_is_left() -> None:
    tree = LandingTree(CONFLICT)

    session = unheld_session(
        tree,
        keeps_claiming,
        claims_done,
        keeps_claiming,
        puts_work_aside(tree),
        results=[False, False, True, False, False, False, False],
    )
    await run_until_ended(session, "5", "Add A.", "Add C.")
    board = board_of(session)
    await session.close()
    assert tasks_committed(tree) == ["Fixes task 1."]
    assert [board.get(task_id).fixes for task_id in ("3", "4", "5")] == ["1", "2", "4"]
    assert (board.get("5").status, board.get("5").reason) == ("gave_up", f"Gave up: {WORK_GONE}")
