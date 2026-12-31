import asyncio
from contextlib import AbstractAsyncContextManager

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_SIZES
from orbit.agent.domain.memory import Memory, MemoryGate, MemoryHolding, convert_megabytes

LIMIT = convert_megabytes(4096)

CAPACITY = convert_megabytes(2 * 4096)

ONE_POD_GATE = MemoryGate("as_today", DEFAULT_MEMORY_SIZES, 1)

AS_TURN = MemoryHolding("ahead", "agent", "lends")

AS_CHECK = MemoryHolding("ahead", "pod", "lends")


async def find_capacity() -> Memory:
    return CAPACITY


async def hold_until(
    held: AbstractAsyncContextManager[None], started: asyncio.Event, removed: asyncio.Event
) -> None:
    async with held:
        started.set()
        await removed.wait()


async def start_holding(
    memory: ContainerMemory, asker: str | None, holding: MemoryHolding
) -> tuple[asyncio.Task[None], asyncio.Event, asyncio.Event]:
    started, removed = asyncio.Event(), asyncio.Event()
    task = asyncio.create_task(
        hold_until(memory.hold("a", "s", asker, LIMIT, holding), started, removed)
    )
    return task, started, removed


async def is_started_within(started: asyncio.Event, seconds: float) -> bool:
    try:
        await asyncio.wait_for(started.wait(), seconds)
    except TimeoutError:
        return False
    return True


async def test_a_borrowing_check_starts_when_a_place_frees_behind_a_pod_that_cannot_fit() -> None:
    memory = ContainerMemory(ONE_POD_GATE, find_capacity)
    turn, turn_started, turn_removed = await start_holding(memory, "t1", AS_TURN)
    other, other_started, other_removed = await start_holding(memory, "t2", AS_TURN)
    assert await is_started_within(turn_started, 5)
    assert await is_started_within(other_started, 5)
    first, first_started, first_removed = await start_holding(memory, "t1", AS_CHECK)
    assert await is_started_within(first_started, 5)
    taker, _taker_started, taker_removed = await start_holding(memory, None, AS_CHECK)
    check, check_started, check_removed = await start_holding(memory, "t2", AS_CHECK)

    first_removed.set()
    await asyncio.wait_for(first, 5)
    check_passed = await is_started_within(check_started, 2)
    waits = memory.find_waits("a", "s")

    for task in (taker, check):
        task.cancel()
    for removed in (taker_removed, check_removed, turn_removed, other_removed):
        removed.set()
    await asyncio.gather(taker, check, turn, other, return_exceptions=True)
    assert check_passed, (
        f"the borrowing check waits for the place a pod that can't fit holds: {waits}"
    )
