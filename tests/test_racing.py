"""Racing: the next item of an async iterator, unless a pending future settles first, and work
run unless other work ends first."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from orbit.execution.racing import Finished, Interrupted, read_next_before, run_unless


class Items:
    """Items handed over one at a time through ``queue``; ``reading`` is set once a read waits
    for one, and ``hops`` extra loop steps pass between an item's arrival and its delivery."""

    def __init__(self, hops: int = 0) -> None:
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.reading = asyncio.Event()
        self.hops = hops

    async def __call__(self) -> AsyncIterator[str]:
        while True:
            self.reading.set()
            item = await self.queue.get()
            for _ in range(self.hops):
                await asyncio.sleep(0)
            if item is None:
                return
            yield item


def never() -> asyncio.Future[Any]:
    """A future that never settles."""
    return asyncio.get_running_loop().create_future()


def only_this_task_runs() -> bool:
    """Whether the task running now is the only one."""
    return asyncio.all_tasks() == {asyncio.current_task()}


async def test_an_item_available_before_pending_settles_is_returned() -> None:
    items = Items()
    items.queue.put_nowait("first")

    assert await read_next_before(items(), never()) == "first"


async def test_an_item_arriving_while_waiting_is_returned() -> None:
    items = Items()
    reading = asyncio.create_task(read_next_before(items(), never()))
    await items.reading.wait()
    items.queue.put_nowait("first")

    assert await reading == "first"


async def test_an_item_already_queued_when_pending_settles_still_comes_through() -> None:
    items = Items(hops=1)
    pending = never()
    reading = asyncio.create_task(read_next_before(items(), pending))
    await items.reading.wait()
    pending.set_result(None)
    items.queue.put_nowait("first")

    assert await reading == "first"


async def test_pending_settling_with_no_item_ready_gives_none_and_stops_the_read() -> None:
    items = Items()
    pending = never()
    reading = asyncio.create_task(read_next_before(items(), pending))
    await items.reading.wait()
    pending.set_result(None)

    assert await reading is None
    assert only_this_task_runs()


async def test_items_ending_gives_none() -> None:
    items = Items()
    items.queue.put_nowait(None)

    assert await read_next_before(items(), never()) is None


async def test_cancelling_the_caller_stops_the_read() -> None:
    items = Items()
    reading = asyncio.create_task(read_next_before(items(), never()))
    await items.reading.wait()
    reading.cancel()

    with pytest.raises(asyncio.CancelledError):
        await reading
    assert only_this_task_runs()


class Racer:
    """Work that waits until ``go`` is set, then returns ``result``; ``started`` is set once it
    runs, and ``stopped`` once it is cancelled."""

    def __init__(self, result: str) -> None:
        self.result = result
        self.go = asyncio.Event()
        self.started = asyncio.Event()
        self.stopped = False

    async def __call__(self) -> str:
        self.started.set()
        try:
            await self.go.wait()
        except asyncio.CancelledError:
            self.stopped = True
            raise
        return self.result


async def test_work_ending_first_gives_its_result_and_stops_the_interrupt() -> None:
    work, interrupt = Racer("work"), Racer("interrupt")
    racing = asyncio.create_task(run_unless(work(), interrupt()))
    await interrupt.started.wait()
    work.go.set()

    assert await racing == Finished("work")
    assert interrupt.stopped
    assert only_this_task_runs()


async def test_the_interrupt_ending_first_stops_the_work() -> None:
    work, interrupt = Racer("work"), Racer("interrupt")
    racing = asyncio.create_task(run_unless(work(), interrupt()))
    await work.started.wait()
    interrupt.go.set()

    assert await racing == Interrupted()
    assert work.stopped
    assert only_this_task_runs()


async def test_work_and_interrupt_ending_together_give_the_work_s_result() -> None:
    work, interrupt = Racer("work"), Racer("interrupt")
    work.go.set()
    interrupt.go.set()

    assert await run_unless(work(), interrupt()) == Finished("work")


async def test_cancelling_the_race_stops_both_and_is_cancelled() -> None:
    work, interrupt = Racer("work"), Racer("interrupt")
    racing = asyncio.create_task(run_unless(work(), interrupt()))
    await work.started.wait()
    await interrupt.started.wait()
    racing.cancel()

    with pytest.raises(asyncio.CancelledError):
        await racing
    assert work.stopped
    assert interrupt.stopped
    assert only_this_task_runs()


async def test_an_error_from_the_work_goes_on_to_the_caller() -> None:
    async def fail() -> str:
        raise ValueError("broken")

    with pytest.raises(ValueError, match="broken"):
        await run_unless(fail(), Racer("interrupt")())
    assert only_this_task_runs()


async def test_an_error_from_the_interrupt_goes_on_to_the_caller() -> None:
    work = Racer("work")

    async def fail() -> None:
        raise ValueError("broken")

    with pytest.raises(ValueError, match="broken"):
        await run_unless(work(), fail())
    assert work.stopped
    assert only_this_task_runs()
