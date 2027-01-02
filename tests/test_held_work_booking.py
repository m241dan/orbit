import asyncio
from typing import Any

import pytest

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.reviews import WaitingReview
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.protocol import TurnEndReason
from tests.agent_fakes import (
    LINT,
    TRIGGERS,
    Call,
    FakeStore,
    Script,
    checking,
    claims_done,
    counted_on,
    greeted,
    lane_of,
    session_for,
    start,
)
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import (
    FAILED,
    STRESS,
    LandingTree,
    SetSteps,
    list_waiting_to_merge,
    parts_of,
    reviews,
)
from tests.waiting import eventually

KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)
LANDING = "landing"
LANDING_SET = CheckSet(LANDING, (VerificationStep("Landing", (LANDING,), LANDING),))
ON_LANDING = {**TRIGGERS, LANDING: Trigger(on="task_landed", checks=LANDING)}


def holding(store: FakeStore, steps: SetSteps, *tasks: str, **options: Any) -> WorkspaceHost:
    store.holds = (KEPT,)
    defaults: dict[str, Any] = {"review": True, "reviewers": (claims_done,) * 4}
    session, _, _ = session_for(
        *(claims_done for _ in tasks),
        verification=checking((LINT,), steps),
        sets=(STRESS, LANDING_SET),
        store=store,
        triggers=ON_LANDING,
        **(defaults | options),
    )
    return session


def stalls(reached: asyncio.Event) -> Script:
    async def stall(call: Call) -> TurnEndReason:
        await call("get_task")
        reached.set()
        await asyncio.Event().wait()
        return "completed"

    return stall


def landing_steps() -> SetSteps:
    return SetSteps(stress=[True] * 3, landing=[True] * 3)


def reviewed(session: WorkspaceHost) -> list[tuple[str, ...]]:
    return [state.reviewed for state in reviews(session)]


async def start_held(session: WorkspaceHost, prompt: str) -> None:
    _, holds = parts_of(session)
    await greeted(session)
    await eventually(lambda: holds.held)
    await start(session, prompt)


async def reopen(store: FakeStore, steps: SetSteps, tree: LandingTree) -> WorkspaceHost:
    reopened = holding(store, steps, tree=tree, new_id=lambda: "session-2")
    await reopened.open_latest()
    await counted_on(reopened)
    _, holds = parts_of(reopened)
    await eventually(lambda: holds.held and list_waiting_to_merge(reopened) == ("1",))
    return reopened


async def land_after_reopening(store: FakeStore, tree: LandingTree) -> WorkspaceHost:
    steps = landing_steps()
    reopened = await reopen(store, steps, tree)
    sets, holds = parts_of(reopened)
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held and list_waiting_to_merge(reopened) == ())
    await eventually(lambda: steps.runs.count(LANDING) == 1)
    assert await quiet_within(1)
    await reopened.close()
    return reopened


class CrashingStore(FakeStore):
    """A store that keeps no save after the first one holding a booked review, as if orbit
    crashed right after it, until :attr:`crashing` is cleared for the restart."""

    def __init__(self) -> None:
        super().__init__()
        self.crashing = True
        self.crashed = False

    async def save(self, record: SessionRecord, changed: Any = None) -> None:
        if self.crashed and self.crashing:
            return
        await super().save(record, changed)
        booked = record.reviews is not None and any(
            job.reviewed == ("1",) for job in record.reviews.jobs.values()
        )
        self.crashed = self.crashed or booked


async def test_held_work_whose_booking_crashed_right_after_its_save_is_reviewed_once() -> None:
    store, tree, reviewing = CrashingStore(), LandingTree(), asyncio.Event()
    first = holding(store, landing_steps(), "Add A.", tree=tree, reviewers=(stalls(reviewing),))
    await start_held(first, "Add A.")
    await asyncio.wait_for(reviewing.wait(), 10)
    await first.close()
    assert store.crashed
    assert [each.reviewed for each in store.saved[-1].waiting] == ["booked"]
    store.crashing = False

    reopened = await land_after_reopening(store, tree)

    assert reviewed(reopened) == [("1",)]


async def test_held_work_whose_run_is_cancelled_mid_booking_is_saved_and_reviewed_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, tree = FakeStore(), LandingTree()
    first = holding(store, landing_steps(), "Add A.", tree=tree)
    lane, reached, released = lane_of(first), asyncio.Event(), asyncio.Event()
    book_held = lane.book_held

    async def gated(*args: Any) -> WaitingReview:
        reached.set()
        await released.wait()
        return await book_held(*args)

    monkeypatch.setattr(lane, "book_held", gated)
    await start_held(first, "Add A.")
    await asyncio.wait_for(reached.wait(), 10)
    assert [each.state.id for each in store.saved[-1].waiting] == ["1"]
    closing = asyncio.create_task(first.close())
    assert await quiet_within(1)
    released.set()
    await asyncio.wait_for(closing, 10)
    saved = store.saved[-1]
    assert [(each.state.id, each.reviewed) for each in saved.waiting] == [("1", "booked")]

    reopened = await land_after_reopening(store, tree)

    assert reviewed(reopened) == [("1",)]
