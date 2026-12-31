import asyncio
from contextlib import AbstractAsyncContextManager

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_SIZES
from orbit.agent.domain.memory import Memory, MemoryGate, MemoryHolding, convert_megabytes

LIMIT = convert_megabytes(4096)

CAPACITY = convert_megabytes(2 * 4096)

GATE_AS_TODAY = MemoryGate(line="as_today", sizes=DEFAULT_MEMORY_SIZES, local_pods=None)

AS_TURN = MemoryHolding(rank="ahead", kind="agent", lending="lends")

AS_CHECK_OF_A_TURN = MemoryHolding(rank="ahead", kind="pod", lending="lends")


async def find_capacity() -> Memory:
    return CAPACITY


async def hold_until(
    held: AbstractAsyncContextManager[None], started: asyncio.Event, removed: asyncio.Event
) -> None:
    async with held:
        started.set()
        await removed.wait()


async def start_holding(
    memory: ContainerMemory, asker: str, holding: MemoryHolding
) -> tuple[asyncio.Task[None], asyncio.Event, asyncio.Event]:
    started = asyncio.Event()
    removed = asyncio.Event()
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


async def test_a_second_check_of_a_turn_passes_once_the_first_check_ends() -> None:
    memory = ContainerMemory(GATE_AS_TODAY, find_capacity)
    turn, turn_started, turn_removed = await start_holding(memory, "t1", AS_TURN)
    other, other_started, other_removed = await start_holding(memory, "t2", AS_TURN)
    assert await is_started_within(turn_started, 5)
    assert await is_started_within(other_started, 5)
    first, first_started, first_removed = await start_holding(memory, "t1", AS_CHECK_OF_A_TURN)
    second, second_started, second_removed = await start_holding(memory, "t1", AS_CHECK_OF_A_TURN)
    assert await is_started_within(first_started, 5)

    first_removed.set()
    await asyncio.wait_for(first, 5)
    second_passed = await is_started_within(second_started, 2)
    waits = memory.find_waits("a", "s")

    second.cancel()
    for removed in (second_removed, turn_removed, other_removed):
        removed.set()
    await asyncio.gather(second, turn, other, return_exceptions=True)
    assert second_passed, f"the turn's second check still waits for its own turn's memory: {waits}"
