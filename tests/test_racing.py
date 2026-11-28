"""Racing: the next item of an async iterator, unless a pending future settles first."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from orbit.execution.racing import read_next_before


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
