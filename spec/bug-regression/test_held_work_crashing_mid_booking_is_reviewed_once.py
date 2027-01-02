import asyncio
from collections.abc import Iterator
from typing import Any

import pytest

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import Hold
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
from tests.telemetry_helpers import close_every_traced
from tests.waiting import eventually


@pytest.fixture(autouse=True)
def telemetry_closed() -> Iterator[None]:
    close_every_traced()
    yield
    close_every_traced()


KEPT = Hold("stress", "base", "Stress tests", FAILED, 1)
LANDING = "landing"
LANDING_SET = CheckSet(LANDING, (VerificationStep("Landing", (LANDING,), LANDING),))
ON_LANDING = {**TRIGGERS, LANDING: Trigger(on="task_landed", checks=LANDING)}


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


def holding(store: FakeStore, steps: SetSteps, *scripts: Script, **options: Any) -> WorkspaceHost:
    store.holds = (KEPT,)
    defaults: dict[str, Any] = {"review": True, "reviewers": (claims_done,) * 4}
    session, _, _ = session_for(
        *scripts,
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


def reviewed(session: WorkspaceHost) -> list[tuple[str, ...]]:
    return [state.reviewed for state in reviews(session)]


async def test_held_work_whose_booking_crashed_partway_is_not_reviewed_a_second_time() -> None:
    store, tree, reviewing = CrashingStore(), LandingTree(), asyncio.Event()
    first = holding(
        store,
        SetSteps(stress=[True] * 3, landing=[True] * 3),
        claims_done,
        tree=tree,
        reviewers=(stalls(reviewing),),
    )
    _, first_holds = parts_of(first)
    await greeted(first)
    await eventually(lambda: first_holds.held)
    await start(first, "Add A.")
    await asyncio.wait_for(reviewing.wait(), 10)
    await first.close()
    assert store.crashed
    store.crashing = False

    steps = SetSteps(stress=[True] * 3, landing=[True] * 3)
    reopened = holding(store, steps, tree=tree, new_id=lambda: "session-2")
    await reopened.open_latest()
    await counted_on(reopened)
    sets, holds = parts_of(reopened)
    await eventually(lambda: holds.held and list_waiting_to_merge(reopened) == ("1",))
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held and list_waiting_to_merge(reopened) == ())
    await eventually(lambda: steps.runs.count(LANDING) == 1)
    assert await quiet_within(1)
    await reopened.close()

    assert reviewed(reopened) == [("1",)]
