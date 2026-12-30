import asyncio

import pytest

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.memory import Memory, MemoryWait, convert_megabytes
from tests.memory_fakes import TODAYS_GATE, as_pod
from tests.waiting import eventually

LIMIT = convert_megabytes(4096)


class Holder:
    """A hold of ``limit`` for the ``a`` workspace's session ``s`` asked for by ``asker`` at
    ``memory``, kept from :meth:`start` until :meth:`end`; :attr:`started` is set once it holds."""

    def __init__(self, memory: ContainerMemory, asker: str | None, limit: Memory = LIMIT) -> None:
        self.held = memory.hold("a", "s", asker, limit, as_pod("ahead"))
        self.started = asyncio.Event()
        self._ended = asyncio.Event()
        self.task = asyncio.create_task(self._live())

    async def _live(self) -> None:
        async with self.held:
            self.started.set()
            await self._ended.wait()

    async def end(self) -> None:
        self._ended.set()
        await asyncio.wait_for(self.task, 5)


async def started(memory: ContainerMemory, asker: str | None, limit: Memory = LIMIT) -> Holder:
    holder = Holder(memory, asker, limit)
    await asyncio.wait_for(holder.started.wait(), 5)
    return holder


def capacity_of(capacity: Memory) -> ContainerMemory:
    async def find_capacity() -> Memory:
        return capacity

    return ContainerMemory(TODAYS_GATE, find_capacity)


@pytest.mark.parametrize("turns", [1, 2])
async def test_two_checks_of_one_turn_both_pass_while_the_first_borrows_its_limit(
    turns: int,
) -> None:
    memory = capacity_of(convert_megabytes(turns * 4096))
    holders = [await started(memory, f"t{number}") for number in range(1, turns + 1)]

    first = await started(memory, "t1")
    second = await started(memory, "t1")

    assert memory.find_waits("a", "s") == ()
    for holder in (first, second, *holders):
        await holder.end()


async def test_nothing_stays_held_after_a_turns_concurrent_checks_and_turns_end() -> None:
    memory = capacity_of(convert_megabytes(2 * 4096))
    turns = [await started(memory, f"t{number}") for number in (1, 2)]
    checks = [await started(memory, "t1") for _ in range(2)]
    for holder in (*checks, *turns):
        await holder.end()

    whole = await started(memory, None, LIMIT + LIMIT)
    await whole.end()
    other = await started(memory, "x")
    later = Holder(memory, None, LIMIT + LIMIT)
    await eventually(lambda: memory.find_waits("a", "s") != ())

    assert memory.find_waits("a", "s") == (MemoryWait(None, LIMIT, LIMIT + LIMIT),)
    await other.end()
    await asyncio.wait_for(later.started.wait(), 5)
    await later.end()
