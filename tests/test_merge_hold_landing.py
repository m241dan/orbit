"""Landing the work that waited for merges to resume, in a session: a hold lifting while a fix runs
lands the work beneath with it; work whose commits a rebase dropped landed nothing; a task that
committed nothing leaves nothing waiting; and once released, work that conflicts, or fails its
recheck after a rebase, is told of as ended without landing, each piece's merge before any state
that no longer shows it waiting."""

import asyncio
from dataclasses import replace
from typing import Any

from orbit.agent.application.ports import Merge
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.merge_holds import Hold, title_fix
from orbit.protocol import Event, SessionStateChanged, TaskMerged
from tests.agent_fakes import (
    LINT,
    TRIGGERS,
    FakeStore,
    Script,
    board_of,
    checking,
    claims_done,
    session_for,
    snapshot_of,
    start,
    work_lane_of,
)
from tests.merge_hold_helpers import (
    FAILED,
    HELD,
    NO_REVIEW,
    STRESS,
    LandingTree,
    Seen,
    SetSteps,
    parts_of,
    reviews,
    status,
    waits_for,
)
from tests.waiting import eventually

KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)

KEPT_WITH_NO_FIX_TO_QUEUE = replace(KEPT, fixes=3)
""":data:`KEPT`, past the fixes it may queue, so no fix is queued for the hold by itself."""


def pass_by_hand_while_the_fix_runs(sets: SetRuns) -> None:
    """Run the stress set by hand, as if the user fixed it; the fix still runs."""
    sets.run("stress", "by-hand")


class SquashingTree(LandingTree):
    """A tree whose landings leave only the landing task's own commit, as a rebase drops the
    commits of the work beneath it left empty."""

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        commits = await super().list_commits(start, end)
        return commits[-1:] if start == "base" else commits


def restored(
    scripts: tuple[Script, ...] = (claims_done,), **options: Any
) -> tuple[WorkspaceHost, SetSteps, Seen]:
    """A session restoring the hold :data:`KEPT`, whose stress set passes when run, its agents
    playing ``scripts``, with ``options`` over the default, and the events it publishes."""
    store = FakeStore()
    store.holds = (KEPT,)
    steps = SetSteps(stress=[True])
    defaults: dict[str, Any] = {
        "verification": checking((LINT,), steps),
        "sets": (STRESS,),
        "tree": LandingTree(),
        "store": store,
        "triggers": NO_REVIEW,
    }
    session, _, _ = session_for(*scripts, **{**defaults, **options})
    return session, steps, Seen(session)


async def waiting_in(session: WorkspaceHost) -> None:
    """Run a task once the hold is restored, until its work waits."""
    _, holds = parts_of(session)
    await eventually(lambda: holds.held)
    await start(session, "Add A.")
    await eventually(lambda: status(session, "1")() == "completed")


async def test_a_hold_lifting_as_a_fix_runs_lands_the_work_beneath_with_it() -> None:
    a_done, fix_done = asyncio.Event(), asyncio.Event()
    steps = SetSteps(stress=[False, True])
    session, _, _ = session_for(
        waits_for(a_done),
        waits_for(fix_done),
        verification=checking((LINT,), steps),
        sets=(STRESS,),
        tree=LandingTree(),
        triggers=NO_REVIEW,
    )
    seen = Seen(session)
    sets, holds = parts_of(session)
    await start(session, "Add A.")
    await eventually(lambda: status(session, "1")() == "running")
    sets.run("stress", "nightly")
    await eventually(lambda: holds.held)
    a_done.set()
    await eventually(lambda: status(session, "2")() == "running")
    pass_by_hand_while_the_fix_runs(sets)
    await eventually(lambda: not holds.held)
    fix_done.set()
    await eventually(lambda: len(seen.merged()) == 2)
    seen.close()
    await session.close()
    assert seen.merged() == [("1", "c1"), ("2", "c2")]
    assert seen.notices() == [HELD, "Merges resumed: stress passed."]
    assert steps.runs == ["stress", "stress"]


def waiting(session: WorkspaceHost) -> tuple[str, ...]:
    """The ids of the tasks whose work waits in the session's tree."""
    lane = work_lane_of(session)
    assert lane is not None
    return lane.waiting_to_merge


async def test_work_beneath_whose_commits_were_dropped_landed_nothing() -> None:
    a_done = asyncio.Event()
    steps = SetSteps(stress=[False, True])
    session, _, _ = session_for(
        waits_for(a_done),
        claims_done,
        reviewers=(claims_done,),
        verification=checking((LINT,), steps),
        sets=(STRESS,),
        tree=SquashingTree(),
        review=True,
    )
    seen = Seen(session)
    sets, holds = parts_of(session)
    await start(session, "Add A.")
    await eventually(lambda: status(session, "1")() == "running")
    sets.run("stress", "nightly")
    await eventually(lambda: holds.held)
    a_done.set()
    await eventually(lambda: not holds.held)
    shown = await snapshot_of(session)
    seen.close()
    await session.close()
    assert seen.merged() == [("2", "c2")]
    assert shown.waiting_to_merge == () and reviews(session) == []


async def test_work_waiting_around_a_fix_that_conflicted_lands_with_its_own_commits() -> None:
    conflict = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")
    store = FakeStore()
    store.holds = (KEPT_WITH_NO_FIX_TO_QUEUE,)
    session, _, _ = session_for(
        claims_done,
        claims_done,
        claims_done,
        claims_done,
        verification=checking((LINT,), SetSteps(stress=[True])),
        sets=(STRESS,),
        tree=LandingTree(conflict),
        store=store,
        triggers=NO_REVIEW,
    )
    seen = Seen(session)
    _, holds = parts_of(session)
    await eventually(lambda: holds.held)
    fix = title_fix("stress")
    await start(session, "Add A.", fix, "Add B.", fix)
    await eventually(lambda: not holds.held)
    seen.close()
    await session.close()
    assert seen.merged() == [("1", "c1"), ("3", "c3"), ("4", "c4")]


async def test_a_task_that_committed_nothing_leaves_nothing_waiting() -> None:
    session, _, seen = restored(tree=LandingTree(empty=True))
    await waiting_in(session)
    shown = await snapshot_of(session)
    seen.close()
    await session.close()
    assert shown.waiting_to_merge == () and seen.merged() == []


async def test_released_work_that_conflicts_is_told_of_with_the_detail_and_landed_nothing() -> None:
    conflict = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")
    session, _, seen = restored(tree=LandingTree(conflict), review=True, triggers=TRIGGERS)
    await waiting_in(session)
    sets, holds = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: any(isinstance(e, TaskMerged) for e in seen.events))
    shown = await snapshot_of(session)
    seen.close()
    await session.close()
    assert [e for e in seen.events if isinstance(e, TaskMerged)] == [
        TaskMerged(task_id="1", result="conflict", detail=conflict.detail)
    ]
    assert shown.waiting_to_merge == () and not holds.held and reviews(session) == []


async def test_released_work_that_conflicts_says_so_on_its_task() -> None:
    conflict = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")
    session, _, seen = restored(tree=LandingTree(conflict))
    await waiting_in(session)
    sets, _ = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: board_of(session).get("1").merge is not None)
    shown = await snapshot_of(session)
    seen.close()
    await session.close()

    assert [task.merge for task in shown.tasks] == ["conflict"]


async def test_released_work_that_conflicts_names_no_commit_on_its_task() -> None:
    conflict = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")
    session, _, seen = restored(tree=LandingTree(conflict))
    await waiting_in(session)
    sets, _ = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: board_of(session).get("1").merge is not None)
    shown = await snapshot_of(session)
    seen.close()
    await session.close()

    assert [(task.merge, task.commit) for task in shown.tasks] == [("conflict", None)]


async def test_released_work_failing_its_recheck_after_a_rebase_landed_nothing() -> None:
    session, steps, seen = restored(tree=LandingTree(Merge("rebased")))
    steps.task_results = [True, False]
    await waiting_in(session)
    sets, holds = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held and steps.task_results == [])
    await eventually(lambda: waiting(session) == ())
    seen.close()
    await session.close()
    assert seen.merged() == []


def check_state_after_merges(session: WorkspaceHost) -> None:
    """Have the session publish its state as soon as its work lane publishes each merge, as a
    viewer attaching meanwhile would."""
    lane = work_lane_of(session)
    assert lane is not None
    publish = lane._publish

    async def publish_then_check(event: Event) -> None:
        await publish(event)
        if isinstance(event, TaskMerged):
            session.check_state()

    lane._publish = publish_then_check


def released_before_merged(events: list[Event], task_ids: set[str]) -> set[str]:
    """The tasks among ``task_ids`` that a state in ``events`` showed no longer waiting, once
    one had, before their merge was told of."""
    return {
        task_id
        for index, event in enumerate(events)
        if isinstance(event, SessionStateChanged)
        for task_id in task_ids - set(event.waiting_to_merge)
        if is_shown_waiting(events[:index], task_id) and not is_merged(events[:index], task_id)
    }


def is_shown_waiting(events: list[Event], task_id: str) -> bool:
    """Whether a state in ``events`` showed task ``task_id``'s work waiting."""
    return any(
        isinstance(event, SessionStateChanged) and task_id in event.waiting_to_merge
        for event in events
    )


def is_merged(events: list[Event], task_id: str) -> bool:
    """Whether ``events`` told of task ``task_id``'s merge."""
    return any(isinstance(event, TaskMerged) and event.task_id == task_id for event in events)


async def test_released_pieces_that_conflict_are_each_told_of_before_they_stop_waiting() -> None:
    conflict = Merge("conflict", "The work on orbit/coder conflicts with main: a.txt.")
    session, _, seen = restored(tree=LandingTree(conflict), scripts=(claims_done, claims_done))
    _, holds = parts_of(session)
    await eventually(lambda: holds.held)
    check_state_after_merges(session)
    await start(session, "Add A.", "Add B.")
    await eventually(lambda: waiting(session) == ("1", "2"))
    sets, _ = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: waiting(session) == () and not holds.held)
    seen.close()
    await session.close()
    merges = [e for e in seen.events if isinstance(e, TaskMerged)]
    assert [(m.task_id, m.result) for m in merges] == [("1", "conflict"), ("2", "conflict")]
    assert released_before_merged(seen.told, {"1", "2"}) == set()


async def test_released_work_failing_its_recheck_is_told_of_as_rebased_with_the_failure() -> None:
    session, steps, seen = restored(tree=LandingTree(Merge("rebased")))
    steps.task_results = [True, False]
    await waiting_in(session)
    sets, holds = parts_of(session)
    sets.run("stress", "nightly")
    await eventually(lambda: waiting(session) == () and not holds.held)
    seen.close()
    await session.close()
    assert [e for e in seen.events if isinstance(e, TaskMerged)] == [
        TaskMerged(task_id="1", result="rebased", detail="Lint failed after rebasing")
    ]
