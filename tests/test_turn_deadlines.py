import asyncio
from datetime import timedelta

from orbit.agent.application.turn_deadlines import DeadlineClock, TurnDeadline
from orbit.execution.cancelling import stop
from tests.background_fakes import FakeMonotonicClock, GatedSleep
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

TWO_MINUTES = timedelta(minutes=2)


def deadline_of(minutes: float | None) -> tuple[TurnDeadline, FakeMonotonicClock, GatedSleep]:
    clock, sleep = FakeMonotonicClock(), GatedSleep()
    return TurnDeadline(minutes, DeadlineClock(clock, sleep)), clock, sleep


async def test_a_deadline_never_started_waits_for_nothing() -> None:
    deadline, clock, sleep = deadline_of(2)
    waiting = asyncio.create_task(deadline.wait_out())
    clock.move_on(timedelta(hours=1))

    assert await quiet_within(1)
    assert not waiting.done() and sleep.lengths == []
    await stop(waiting)


async def test_a_started_deadline_ends_once_its_minutes_have_passed() -> None:
    deadline, clock, sleep = deadline_of(2)
    deadline.start()
    waiting = asyncio.create_task(deadline.wait_out())
    await eventually(lambda: sleep.sleeping)
    clock.move_on(TWO_MINUTES)
    sleep.wake()

    await asyncio.wait_for(waiting, 5)
    assert sleep.lengths == [TWO_MINUTES]


async def test_a_sleep_ending_early_is_followed_by_one_for_the_time_left() -> None:
    deadline, clock, sleep = deadline_of(2)
    deadline.start()
    waiting = asyncio.create_task(deadline.wait_out())
    await eventually(lambda: sleep.sleeping)
    clock.move_on(timedelta(minutes=1))
    sleep.wake()

    await eventually(lambda: len(sleep.lengths) == 2)
    assert sleep.lengths == [TWO_MINUTES, timedelta(minutes=1)]
    assert not waiting.done()
    await stop(waiting)


async def test_time_spent_waiting_in_the_memory_line_is_not_counted() -> None:
    deadline, clock, sleep = deadline_of(2)
    deadline.start()
    waiting = asyncio.create_task(deadline.wait_out())
    await eventually(lambda: sleep.sleeping)
    clock.move_on(timedelta(seconds=30))
    deadline.begin_wait()
    await eventually(lambda: not sleep.sleeping)
    clock.move_on(timedelta(hours=1))
    deadline.end_wait()

    await eventually(lambda: sleep.sleeping)
    assert sleep.lengths == [TWO_MINUTES, timedelta(seconds=90)]
    assert not waiting.done()
    await stop(waiting)


async def test_without_a_limit_the_deadline_never_ends() -> None:
    deadline, clock, sleep = deadline_of(None)
    deadline.start()
    waiting = asyncio.create_task(deadline.wait_out())
    clock.move_on(timedelta(days=1))

    assert await quiet_within(1)
    assert not waiting.done() and sleep.lengths == []
    await stop(waiting)
