import asyncio
from datetime import datetime, timedelta, tzinfo

import pytest

from orbit.agent.application import keeper
from orbit.agent.application.turn_deadlines import DeadlineClock, TurnDeadline

CLOCK_STEP = timedelta(minutes=40)


class SteppedDatetime(datetime):
    step = timedelta()

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> SteppedDatetime:
        real = datetime.now(tz) + cls.step
        return cls.fromtimestamp(real.timestamp(), real.tzinfo)


async def sleep_until_cancelled(duration: timedelta) -> None:
    await asyncio.Event().wait()


async def run_through_a_clock_step() -> bool:
    deadline = TurnDeadline(30, DeadlineClock(sleep=sleep_until_cancelled))
    deadline.start()
    waiting = asyncio.create_task(deadline.wait_out())
    await asyncio.sleep(0)
    SteppedDatetime.step = CLOCK_STEP
    deadline.begin_wait()
    deadline.end_wait()
    for _ in range(20):
        await asyncio.sleep(0)
    ended = waiting.done()
    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    return ended


def test_wall_clock_step_forward_leaves_default_role_time_limit_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(keeper, "datetime", SteppedDatetime)
    monkeypatch.setattr(SteppedDatetime, "step", timedelta())

    assert not asyncio.run(run_through_a_clock_step())
