import asyncio
from datetime import datetime, timedelta, tzinfo

import pytest

from orbit.agent.application import keeper
from orbit.agent.application.turn_deadlines import DeadlineClock, TurnDeadline
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import stop
from tests.agent_fakes import build_desk
from tests.background_fakes import GatedSleep
from tests.waiting import eventually

CLOCK_STEP = timedelta(minutes=40)


class SteppedDatetime(datetime):
    """The wall clock, stepped forward by :attr:`step`."""

    step = timedelta()

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> SteppedDatetime:
        stepped = datetime.now(tz) + cls.step
        return cls.fromtimestamp(stepped.timestamp(), stepped.tzinfo)


@pytest.fixture(autouse=True)
def stepped_wall_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keeper, "datetime", SteppedDatetime)
    monkeypatch.setattr(SteppedDatetime, "step", timedelta())


async def test_a_wall_clock_step_past_the_limit_leaves_the_default_deadline_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleep = GatedSleep()
    deadline = TurnDeadline(30, DeadlineClock(sleep=sleep))
    deadline.start()
    waiting = asyncio.create_task(deadline.wait_out())
    await eventually(lambda: sleep.sleeping)
    monkeypatch.setattr(SteppedDatetime, "step", CLOCK_STEP)
    deadline.begin_wait()
    deadline.end_wait()

    await eventually(lambda: len(sleep.lengths) == 2)
    assert sleep.lengths[1] > timedelta(minutes=29)
    assert not waiting.done()
    await stop(waiting)


def test_a_desks_deadline_clock_ignores_a_wall_clock_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk, _ = build_desk(ignore_awaited)
    read = desk.agents.deadline_clock.read
    before = read()
    monkeypatch.setattr(SteppedDatetime, "step", CLOCK_STEP)

    assert read() - before < timedelta(minutes=1)
