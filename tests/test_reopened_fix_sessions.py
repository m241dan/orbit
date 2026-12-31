import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.merge_holds import (
    FindingHold,
    word_finding_held,
    word_finding_rechecked,
    word_finding_resumed,
    word_unchecked,
)
from orbit.agent.domain.usage_limits import FIX_ERROR_NOTE
from orbit.execution import ignore_awaited
from orbit.protocol import BUGS_REVIEWER, EditTask, RunTasks, TaskState
from tests.agent_fakes import FakeStore, errs, holds_of, lane_of, send, start, turns_of
from tests.lens_sessions import CRASH, Act, Cast, files, finds, held_session, status, titled
from tests.merge_hold_helpers import LandingTree, Seen, SetSteps
from tests.waiting import eventually

HELD = word_finding_held(FindingHold(BUGS_REVIEWER, "c1", "Fix the crash", "", None), "queued")
UNCHECKED = word_unchecked(BUGS_REVIEWER)
RECHECKED = word_finding_rechecked(BUGS_REVIEWER)
RESUMED = word_finding_resumed(BUGS_REVIEWER)

Reopen = Callable[[WorkspaceHost, TaskState], Awaitable[None]]


FINDS_CRASH = finds(CRASH)
FINDS_NOTHING = finds()


def cast(*fixes: Act, found: Act = FINDS_CRASH, rechecked: Act = FINDS_NOTHING) -> Cast:
    return Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [found, rechecked, finds()],
            "as tests-reviewer": [finds(), finds(), finds()],
            "Please fix the crash": list(fixes),
        }
    )


def session_of(played: Cast, **options: Any) -> WorkspaceHost:
    return held_session(played, files(("Fix the crash", "F1", "blocking")), **options)


async def left_unchecked(session: WorkspaceHost, seen: Seen) -> TaskState:
    await start(session, "Add A.")
    await eventually(lambda: UNCHECKED in seen.notices())
    [fix] = titled(session, "Fix the crash")
    assert fix.status == "error"
    await eventually(lambda: not turns_of(session).running)
    return fix


async def edits(session: WorkspaceHost, fix: TaskState) -> None:
    task = fix.task.model_copy(update={"prompt": f"{fix.task.prompt}\n\nMind empty input."})
    await send(session, EditTask(task_id=fix.id, task=task))
    await send(session, RunTasks())


async def requeues(session: WorkspaceHost, fix: TaskState) -> None:
    await send(session, EditTask(task_id=fix.id, task=fix.task))
    await send(session, RunTasks())


async def reruns(session: WorkspaceHost, fix: TaskState) -> None:
    await send(session, RunTasks())


REOPENINGS = pytest.mark.parametrize("reopen", [edits, requeues, reruns])


@REOPENINGS
async def test_an_errored_fix_run_again_and_landing_has_its_clearing_review_lift_the_hold(
    reopen: Reopen,
) -> None:
    session = session_of(cast(errs, ignore_awaited))
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    await reopen(session, fix)
    await eventually(lambda: RESUMED in seen.notices())
    holds = holds_of(session)
    landed = status(session, fix.id)
    seen.close()
    await session.close()

    assert seen.notices() == [HELD, UNCHECKED, RECHECKED, RESUMED]
    assert holds is not None and not holds.held
    assert landed == "completed"
    assert [task_id for task_id, _ in seen.merged()] == ["1", fix.id]


@REOPENINGS
async def test_an_errored_fix_run_again_whose_review_finds_the_crash_again_keeps_the_hold(
    reopen: Reopen,
) -> None:
    session = session_of(cast(errs, ignore_awaited, rechecked=FINDS_CRASH))
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    await reopen(session, fix)
    await eventually(lambda: seen.notices().count(UNCHECKED) == 2)
    holds = holds_of(session)
    seen.close()
    await session.close()

    assert seen.notices() == [HELD, UNCHECKED, RECHECKED, UNCHECKED]
    assert holds is not None and holds.held and holds.checking == ()


async def test_an_errored_fix_erring_again_leaves_the_hold_unchecked_again() -> None:
    session = session_of(cast(errs, errs))
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    await reruns(session, fix)
    await eventually(lambda: seen.notices().count(UNCHECKED) == 2)
    holds = holds_of(session)
    seen.close()
    await session.close()

    assert seen.notices() == [HELD, UNCHECKED, RECHECKED, UNCHECKED]
    assert holds is not None and holds.held and holds.checking == ()


async def test_an_errored_fix_edited_then_run_is_checked_in_one_batch_alone() -> None:
    session = session_of(cast(errs, ignore_awaited))
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    await send(session, EditTask(task_id=fix.id, task=fix.task))
    await eventually(lambda: RECHECKED in seen.notices())
    [edited] = titled(session, "Fix the crash")
    await send(session, RunTasks())
    await eventually(lambda: RESUMED in seen.notices())
    [landed] = titled(session, "Fix the crash")
    seen.close()
    await session.close()

    assert edited.batch != fix.batch and landed.batch == edited.batch
    assert seen.notices() == [HELD, UNCHECKED, RECHECKED, RESUMED]


async def test_an_errored_fix_edited_across_a_restart_lifts_the_hold_once_it_lands() -> None:
    store, tree = FakeStore(), LandingTree()
    session = session_of(cast(errs), store=store, tree=tree)
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    await send(session, EditTask(task_id=fix.id, task=fix.task))
    await eventually(lambda: RECHECKED in seen.notices())
    seen.close()
    await session.close()

    reopened = session_of(
        cast(ignore_awaited, found=FINDS_NOTHING),
        store=store,
        tree=tree,
        new_id=lambda: "session-2",
    )
    await reopened.open_latest()
    again = Seen(reopened)
    holds = holds_of(reopened)
    await eventually(lambda: holds is not None and holds.held)
    assert holds is not None and [hold.batch for hold in holds.checking] == [
        titled(reopened, "Fix the crash")[0].batch
    ]
    await send(reopened, RunTasks())
    await eventually(lambda: RESUMED in again.notices())
    again.close()
    await reopened.close()

    assert not holds.held


async def test_an_errored_fix_reopened_twice_at_once_is_checked_in_the_one_batch_it_runs_in() -> (
    None
):
    session = session_of(cast(errs))
    seen = Seen(session)
    fix = await left_unchecked(session, seen)
    lane = lane_of(session)
    await asyncio.gather(lane.reopen_fix(fix.id), lane.reopen_fix(fix.id))
    await eventually(lambda: RECHECKED in seen.notices())
    holds = holds_of(session)
    [reopened] = titled(session, "Fix the crash")
    open_batches = lane.planner.open_batches
    seen.close()
    await session.close()

    assert holds is not None and [hold.batch for hold in holds.checking] == [reopened.batch]
    assert open_batches == (reopened.batch,)
    assert seen.notices() == [HELD, UNCHECKED, RECHECKED]


async def test_an_errored_follow_on_fix_run_again_rechecks_its_root_fixs_hold() -> None:
    steps = SetSteps()
    steps.task_results = [True, False, False]
    played = Cast(
        {
            "Add A": [ignore_awaited],
            "as bugs-reviewer": [FINDS_CRASH, FINDS_NOTHING, finds()],
            "as tests-reviewer": [finds(), finds(), finds()],
            "Fix the failed verification step": [errs, ignore_awaited],
            "Please fix the crash": [ignore_awaited],
        }
    )
    session = session_of(played, steps=steps, limits=Limits(max_attempts=1))
    seen = Seen(session)
    await start(session, "Add A.")
    await eventually(lambda: UNCHECKED in seen.notices())
    [fix] = titled(session, "Fix the crash")
    [follow_on] = titled(session, "Fix the failed verification step")
    await eventually(lambda: not turns_of(session).running)
    await reruns(session, follow_on)
    await eventually(lambda: RESUMED in seen.notices())
    holds = holds_of(session)
    landed = status(session, follow_on.id)
    seen.close()
    await session.close()

    assert (follow_on.fixes, follow_on.status) == (fix.id, "error")
    assert seen.notices() == [HELD, UNCHECKED, FIX_ERROR_NOTE, RECHECKED, RESUMED]
    assert holds is not None and not holds.held
    assert landed == "completed"
