import asyncio
from contextlib import AbstractAsyncContextManager

import pytest

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_SIZES
from orbit.agent.domain.memory import Memory, MemoryGate, MemoryLine, convert_megabytes
from tests.loop_quiet import quiet_within
from tests.memory_fakes import as_pod, as_turn
from tests.waiting import eventually

LIMIT = convert_megabytes(4096)


class Held:
    """``held`` entered in a task of its own and kept until :meth:`end`; :attr:`started` is set
    once it's entered."""

    def __init__(self, held: AbstractAsyncContextManager[None]) -> None:
        self.started = asyncio.Event()
        self._ended = asyncio.Event()
        self.task = asyncio.create_task(self._live(held))

    async def _live(self, held: AbstractAsyncContextManager[None]) -> None:
        async with held:
            self.started.set()
            await self._ended.wait()

    async def end(self) -> None:
        self._ended.set()
        await asyncio.wait_for(self.task, 5)


async def entered(held: AbstractAsyncContextManager[None]) -> Held:
    holder = Held(held)
    await asyncio.wait_for(holder.started.wait(), 5)
    return holder


def gated_within(line: MemoryLine, capacity: Memory) -> ContainerMemory:
    async def find_capacity() -> Memory:
        return capacity

    return ContainerMemory(MemoryGate(line, DEFAULT_MEMORY_SIZES, 1), find_capacity)


@pytest.mark.parametrize(
    ("line", "turns"), [("as_today", ("t1", "t2")), ("as_today", ("t1",)), ("pod_room", ("t1",))]
)
async def test_a_borrowing_check_takes_the_freed_place_ahead_of_a_pod_that_cannot_fit(
    line: MemoryLine, turns: tuple[str, ...]
) -> None:
    memory = gated_within(line, convert_megabytes(4096 * len(turns)))
    held = [await entered(memory.hold("a", "s", turn, LIMIT, as_turn("ahead"))) for turn in turns]
    first = await entered(memory.hold("a", "s", "t1", LIMIT, as_pod("ahead")))
    taker = Held(memory.hold("b", "s", None, LIMIT, as_pod("ahead")))
    await eventually(lambda: memory.find_waits("b", "s") != ())
    check = Held(memory.hold("a", "s", turns[-1], LIMIT, as_pod("ahead")))
    await eventually(lambda: memory.find_waits("a", "s") != ())

    await first.end()
    await quiet_within(5)

    assert check.started.is_set()
    assert not taker.started.is_set()
    for holder in (check, *held):
        await holder.end()
    await eventually(taker.started.is_set)
    await taker.end()
