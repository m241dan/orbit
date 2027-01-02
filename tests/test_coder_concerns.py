import asyncio
from functools import partial
from typing import Any

from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.ports import Merge
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.reviews import CONCERNS_HEADING
from orbit.agent.domain.sessions import SavedWaiting
from orbit.agent.domain.summary_notes import SummaryNotes
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import ActivateSession, NewSession, RunTasks, TaskMerged, TaskSpec
from tests.agent_fakes import (
    LINT,
    REVIEW,
    REVIEW_TRIGGER,
    ROLES,
    TRIGGERS,
    FakeHalt,
    FakeStore,
    FakeTree,
    Script,
    beside_for,
    board,
    board_of,
    checking,
    claims_done,
    counted_on,
    desk_for,
    greeted,
    run,
    send,
    session_for,
    settle,
    start,
    work_lane_of,
)
from tests.habitat_fakes import PlacedSteps
from tests.history_tree import HistoryTree
from tests.lane_fakes import Hearing
from tests.merge_hold_helpers import (
    FAILED,
    NO_REVIEW,
    STRESS,
    LandingTree,
    SetSteps,
    list_waiting_to_merge,
    parts_of,
    reviews,
    status,
    waits_for,
)
from tests.pair_pods import PairedMail
from tests.waiting import eventually

CONCERN = "retries aren't bounded"
SUMMARY = f"Add the widget\nConcern: {CONCERN}"
CONCERN_LINE = f"- Task 1: {CONCERN}"
FIX_CONCERN = "the fix skips the cache"
FIX_SUMMARY = f"Fix it\nConcern: {FIX_CONCERN}"
KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)
CONFLICT = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")

TELLING = {
    **TRIGGERS,
    REVIEW: REVIEW_TRIGGER.model_copy(update={"prompt": "Review {commit}.\n\n{concerns}"}),
}


def concerned(summary: str = SUMMARY, **options: Any) -> WorkspaceHost:
    defaults: dict[str, Any] = {
        "reviewers": (claims_done,),
        "review": True,
        "triggers": TELLING,
        "tree": FakeTree(),
    }
    session, _, _ = session_for(partial(claims_done, summary=summary), **(defaults | options))
    return session


def review_prompts(session: WorkspaceHost) -> list[str]:
    return [state.task.prompt for state in reviews(session)]


def concerns_of(session: WorkspaceHost) -> dict[str, tuple[str, ...]]:
    lane = work_lane_of(session)
    assert isinstance(lane, WorkLane)
    return {task_id: notes.concerns for task_id, notes in lane._summary_notes.items()}


def held(store: FakeStore, tree: FakeTree, **options: Any) -> WorkspaceHost:
    store.holds = (KEPT,)
    return concerned(
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        tree=tree,
        store=store,
        **options,
    )


async def complete_while_held(session: WorkspaceHost) -> None:
    _, holds = parts_of(session)
    await greeted(session)
    await eventually(lambda: holds.held)
    await start(session, "Add the widget.")
    await eventually(lambda: status(session, "1")() == "completed")
    assert list_waiting_to_merge(session) == ("1",)


async def lift_hold(session: WorkspaceHost) -> None:
    sets, holds = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held and list_waiting_to_merge(session) == ())


async def test_held_work_carries_its_concerns_to_the_review_booked_as_it_waits() -> None:
    session = held(FakeStore(), LandingTree())
    await complete_while_held(session)
    await eventually(lambda: len(reviews(session)) == 1)

    await lift_hold(session)
    await session.close()

    [prompt] = review_prompts(session)
    assert prompt == f"Review c1.\n\n{CONCERNS_HEADING}\n{CONCERN_LINE}"


async def test_held_work_whose_stacked_merge_fails_forgets_its_concerns() -> None:
    session = held(FakeStore(), LandingTree(CONFLICT))
    await complete_while_held(session)
    assert concerns_of(session) == {"1": (CONCERN,)}

    await lift_hold(session)
    await session.close()

    assert concerns_of(session) == {}
    assert [state.reviewed for state in reviews(session)] == [("1",)]


async def test_work_rebased_onto_a_moved_base_carries_its_concerns_to_the_landed_commit() -> None:
    tree = FakeTree(Merge("rebased"), Merge("merged"))
    tree.rebased_bases = ["moved"]
    session = concerned(tree=tree)

    events = await asyncio.wait_for(run(session), 5)
    await eventually(lambda: len(reviews(session)) == 1)
    await session.close()

    assert TaskMerged(task_id="1", result="merged", commit="c1") in events
    assert review_prompts(session) == [f"Review c1.\n\n{CONCERNS_HEADING}\n{CONCERN_LINE}"]


async def test_work_that_doesnt_merge_forgets_its_concerns_and_books_no_review() -> None:
    session = concerned(tree=FakeTree(CONFLICT))

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    assert [state.status for state in board(events)] == ["completed"]
    assert concerns_of(session) == {}
    assert reviews(session) == []


async def review_prompt_of(summary: str) -> str:
    session = concerned(summary, triggers=TRIGGERS)
    await asyncio.wait_for(run(session), 5)
    await eventually(lambda: len(reviews(session)) == 1)
    await session.close()
    [prompt] = review_prompts(session)
    return prompt


async def test_a_projects_own_review_template_without_concerns_renders_as_before() -> None:
    with_concern = await review_prompt_of(SUMMARY)
    assert with_concern == await review_prompt_of("Add the widget")
    assert CONCERN not in with_concern


async def test_a_landing_with_reviews_off_drops_its_concerns() -> None:
    session = concerned(review=False)

    await asyncio.wait_for(run(session), 5)
    await session.close()

    assert concerns_of(session) == {}


def told(task_id: str, concern: str) -> str:
    return f"{CONCERNS_HEADING}\n- Task {task_id}: {concern}"


async def reopen_held(store: FakeStore, tree: FakeTree) -> WorkspaceHost:
    reopened = held(store, tree, new_id=lambda: "session-2")
    await reopened.open_latest()
    await counted_on(reopened)
    _, holds = parts_of(reopened)
    await eventually(lambda: holds.held and list_waiting_to_merge(reopened) == ("1",))
    return reopened


async def test_held_work_keeps_its_concerns_across_a_restart_and_its_review_carries_them() -> None:
    store, tree = FakeStore(), LandingTree()
    first = held(store, tree)
    await complete_while_held(first)
    await first.close()
    assert [each.concerns for each in store.saved[-1].waiting] == [(CONCERN,)]

    reopened = await reopen_held(store, tree)
    assert concerns_of(reopened) == {"1": (CONCERN,)}
    await lift_hold(reopened)
    await eventually(lambda: len(reviews(reopened)) == 1)
    await reopened.close()

    assert review_prompts(reopened) == [f"Review c1.\n\n{told('1', CONCERN)}"]


async def test_held_work_reopened_whose_stacked_merge_fails_forgets_its_concerns() -> None:
    store, tree = FakeStore(), LandingTree()
    first = held(store, tree)
    await complete_while_held(first)
    await first.close()
    tree.merges = [CONFLICT]

    reopened = await reopen_held(store, tree)
    await lift_hold(reopened)
    await reopened.close()

    assert concerns_of(reopened) == {}
    assert store.saved[-1].waiting == ()
    assert [state.reviewed for state in reviews(reopened)] == [("1",)]


async def test_work_stacked_beneath_a_landing_fix_carries_only_its_own_concerns_to_its_review() -> (
    None
):
    a_done, fix_done = asyncio.Event(), asyncio.Event()
    session, _, _ = session_for(
        waits_for(a_done, SUMMARY),
        waits_for(fix_done, FIX_SUMMARY),
        reviewers=(claims_done,) * 2,
        verification=checking((LINT,), SetSteps(stress=[False, True])),
        sets=(STRESS,),
        tree=LandingTree(),
        review=True,
        triggers=TELLING,
    )
    sets, holds = parts_of(session)
    await start(session, "Add the widget.")
    await eventually(lambda: status(session, "1")() == "running")
    sets.run("stress", "nightly")
    await eventually(lambda: holds.held)
    a_done.set()
    await eventually(lambda: status(session, "2")() == "running")
    sets.run("stress", "by-hand")
    await eventually(lambda: not holds.held)
    fix_done.set()
    await eventually(lambda: len(reviews(session)) == 1 and concerns_of(session) == {})
    await session.close()

    assert review_prompts(session) == [f"Review c1.\n\n{told('1', CONCERN)}"]


async def test_a_fix_of_held_work_keeps_its_own_concerns_on_its_own_piece() -> None:
    store = FakeStore()
    store.holds = (KEPT,)
    session, _, _ = session_for(
        partial(claims_done, summary=SUMMARY),
        partial(claims_done, summary=FIX_SUMMARY),
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        tree=FakeTree(),
        store=store,
        triggers=NO_REVIEW,
    )
    await complete_while_held(session)

    board_of(session).add(TaskSpec(prompt="Fix the widget."), fixes="1")
    await send(session, RunTasks())
    await eventually(lambda: list_waiting_to_merge(session) == ("1", "2"))
    await session.close()

    assert concerns_of(session) == {"1": (CONCERN,), "2": (FIX_CONCERN,)}
    assert [(each.state.id, each.concerns) for each in store.saved[-1].waiting] == [
        ("1", (CONCERN,)),
        ("2", (FIX_CONCERN,)),
    ]


async def test_switching_sessions_keeps_each_sessions_concerns_with_its_own_waiting_work() -> None:
    store, tree = FakeStore(), LandingTree()
    ids = iter(("session-1", "session-2"))
    session = held(store, tree, new_id=lambda: next(ids))
    await complete_while_held(session)
    await asyncio.wait_for(settle(session), 10)

    await send(session, NewSession(name="other"))
    await eventually(lambda: board_of(session).tasks == ())
    assert concerns_of(session) == {}
    await send(session, ActivateSession(session="session-1"))
    await eventually(lambda: list_waiting_to_merge(session) == ("1",))
    assert concerns_of(session) == {"1": (CONCERN,)}

    await counted_on(session)
    await lift_hold(session)
    await eventually(lambda: len(reviews(session)) == 1)
    await session.close()

    assert review_prompts(session) == [f"Review c1.\n\n{told('1', CONCERN)}"]


def test_work_saved_waiting_without_concerns_reopens_with_none() -> None:
    session = concerned()
    lane = work_lane_of(session)
    assert isinstance(lane, WorkLane)
    state = board_of(session).get(board_of(session).add(TaskSpec(prompt="Add the widget.")))
    saved = SavedWaiting(state=state, count=1, interface_changes=("login takes a token",))

    lane.reset(waiting=(saved,))

    assert lane._summary_notes == {
        state.id: SummaryNotes(interface_changes=("login takes a token",))
    }


def parking_lane(*scripts: Script) -> tuple[WorkLane, Hearing, list[str]]:
    tasks = Tasks(TaskBoard(), ignore_awaited)
    task_ids = [tasks.board.add(TaskSpec(prompt=f"Task {n}.")) for n in range(len(scripts))]
    tree = HistoryTree(*(("src/api.py",), ("README.md",))[: len(scripts)])
    desk = desk_for(ignore_awaited, *scripts, tree=tree, triggers=NO_REVIEW)
    desk.pairs = PairedMail({task_ids[0]}, tasks.board.find)
    verifying = checking((), PlacedSteps()).verification
    verifier = Verifier(verifying, tuple, tasks, ignore_awaited, tree)
    parts = HoldParts(
        tasks,
        lambda: ROLES,
        tree,
        ignore_awaited,
        FakeStore(),
        FakeHalt(),
        ignore_change,
        ignore_change,
    )
    review = Hearing(desk, tasks)
    beside = beside_for(desk, tasks, holds=MergeHolds((), 3, parts), review=review)
    return WorkLane(desk, tasks, verifier, beside), review, task_ids


async def test_parked_work_keeps_its_concerns_across_a_restart_and_hands_them_to_its_review() -> (
    None
):
    lane, review, [paired] = parking_lane(partial(claims_done, summary=SUMMARY))
    assert await asyncio.wait_for(lane.run(), 5) == "finished"
    saved = lane.parked
    assert [each.concerns for each in saved] == [(CONCERN,)]

    lane.reset()
    assert lane._summary_notes == {}
    lane.reset(parked=saved)
    assert lane._summary_notes == {paired: SummaryNotes(concerns=(CONCERN,))}
    assert await lane.land_parked(paired) is None

    assert review.concerns == {paired: (CONCERN,)}
    assert lane._summary_notes == {}


async def test_parked_work_moved_onto_a_moved_base_keeps_its_concerns() -> None:
    lane, _, [paired, _] = parking_lane(partial(claims_done, summary=SUMMARY), claims_done)
    assert await asyncio.wait_for(lane.run(), 5) == "finished"

    assert await lane.rebase_parked(paired) == "rebased"

    assert [each.concerns for each in lane.parked] == [(CONCERN,)]
    assert lane._summary_notes == {paired: SummaryNotes(concerns=(CONCERN,))}


async def test_paired_work_isnt_booked_early_and_is_reviewed_as_it_lands() -> None:
    lane, review, [paired] = parking_lane(claims_done)
    assert await asyncio.wait_for(lane.run(), 5) == "finished"

    assert await lane.land_parked(paired) is None

    assert [heard for heard in review.heard if heard[0] == "held"] == []
    assert review.reviewed == {paired: "at_landing"}
