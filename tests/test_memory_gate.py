"""The memory gate a coder or a check run passes before it starts: it lets runs through while
enough memory is free, or no gate or reading is set, and otherwise holds them, reading again
every 5 seconds with no timeout, until there's enough or their wait is dropped or cancelled."""

import asyncio
from datetime import timedelta

from orbit.agent.application.memory_gate import UNGATED, MemoryGate, MemorySeat
from orbit.agent.domain.memory import MemoryWait
from tests.memory_fakes import GB, FakeMemory, MovedClock
from tests.waiting import eventually

FIVE_SECONDS = timedelta(seconds=5)


def gate_over(memory: FakeMemory, clock: MovedClock, needed: int | None = 2 * GB) -> MemoryGate:
    """A gate reading ``memory``, sleeping on ``clock``, needing ``needed`` bytes free."""
    gate = MemoryGate(memory.read, clock.sleep)
    gate.set_needed(needed)
    return gate


async def slept(clock: MovedClock, count: int) -> None:
    """Wait until ``clock`` has been asked for ``count`` sleeps."""
    await eventually(lambda: len(clock.slept) == count)


async def test_a_run_passes_at_once_while_enough_memory_is_free() -> None:
    clock = MovedClock()
    gate = gate_over(FakeMemory(2 * GB), clock)

    assert await gate.wait("a", "a-1")
    assert clock.slept == []


async def test_a_run_passes_at_once_without_a_gate() -> None:
    clock = MovedClock()
    gate = gate_over(FakeMemory(GB), clock, needed=None)

    assert await gate.wait("a", "a-1")
    assert clock.slept == []


async def test_a_run_passes_at_once_where_memory_cant_be_read() -> None:
    clock = MovedClock()
    gate = gate_over(FakeMemory(None), clock)

    assert await gate.wait("a", "a-1")
    assert clock.slept == []


async def test_the_ungated_gate_never_holds_a_run() -> None:
    assert await UNGATED.wait("a", "a-1")
    assert not UNGATED.find_waits("a", "a-1")


async def test_a_run_waits_while_too_little_is_free_and_starts_once_enough_is() -> None:
    memory, clock = FakeMemory(int(1.2 * GB)), MovedClock()
    gate = gate_over(memory, clock)
    passing = asyncio.create_task(gate.wait("a", "a-1", "t1"))
    await eventually(lambda: clock.sleeping == 1)

    assert gate.find_waits("a", "a-1") == (MemoryWait("t1", int(1.2 * GB), 2 * GB),)
    memory.free = 3 * GB
    clock.move(FIVE_SECONDS)

    assert await asyncio.wait_for(passing, 5)
    assert clock.slept == [FIVE_SECONDS]
    assert not gate.find_waits("a", "a-1")


async def test_a_run_keeps_waiting_with_no_timeout_noting_each_new_reading() -> None:
    memory, clock = FakeMemory(GB), MovedClock()
    gate = gate_over(memory, clock)
    changes: list[tuple[MemoryWait, ...]] = []
    gate.changed = lambda: changes.append(gate.find_waits("a", "a-1"))
    passing = asyncio.create_task(gate.wait("a", "a-1"))
    for sleeps in range(1, 4):
        await slept(clock, sleeps)
        clock.move(FIVE_SECONDS)
    await slept(clock, 4)
    memory.free = int(1.5 * GB)
    clock.move(FIVE_SECONDS)
    await slept(clock, 5)

    assert not passing.done()
    assert changes == [
        (MemoryWait(None, GB, 2 * GB),),
        (MemoryWait(None, int(1.5 * GB), 2 * GB),),
    ]
    passing.cancel()
    await asyncio.gather(passing, return_exceptions=True)
    assert not gate.find_waits("a", "a-1")


async def test_a_dropped_wait_ends_without_passing() -> None:
    clock = MovedClock()
    gate = gate_over(FakeMemory(GB), clock)
    passing = asyncio.create_task(gate.wait("a", "a-1"))
    await eventually(lambda: clock.sleeping == 1)

    gate.drop("a", "a-1")

    assert not await asyncio.wait_for(passing, 5)
    assert clock.sleeping == 0


async def test_dropping_a_workspace_ends_its_every_sessions_waits_alone() -> None:
    clock = MovedClock()
    gate = gate_over(FakeMemory(GB), clock)
    in_a = asyncio.create_task(gate.wait("a", "a-1"))
    in_b = asyncio.create_task(gate.wait("b", "b-1"))
    await eventually(lambda: clock.sleeping == 2)

    gate.drop("a")

    assert not await asyncio.wait_for(in_a, 5)
    assert not in_b.done()
    gate.drop("b", "b-2")
    await eventually(lambda: clock.sleeping == 1)
    assert not in_b.done()
    in_b.cancel()
    await asyncio.gather(in_b, return_exceptions=True)


async def test_a_wait_dropped_as_its_sleep_ends_doesnt_pass() -> None:
    memory, clock = FakeMemory(GB), MovedClock()
    gate = gate_over(memory, clock)
    passing = asyncio.create_task(gate.wait("a", "a-1"))
    await eventually(lambda: clock.sleeping == 1)

    memory.free = 3 * GB
    clock.move(FIVE_SECONDS)
    gate.drop("a", "a-1")

    assert not await asyncio.wait_for(passing, 5)


async def test_a_session_seat_waits_and_drops_for_the_session_it_names() -> None:
    clock = MovedClock()
    gate = gate_over(FakeMemory(GB), clock)
    session = "a-1"
    seat = MemorySeat(lambda: gate, "a", lambda: session)
    passing = asyncio.create_task(seat.wait("t1"))
    await eventually(lambda: clock.sleeping == 1)

    assert seat.waits == (MemoryWait("t1", GB, 2 * GB),)
    seat.drop()

    assert not await asyncio.wait_for(passing, 5)
    assert not seat.waits


async def test_lifting_the_gate_hides_the_waits_and_lets_them_pass_at_the_next_reading() -> None:
    clock = MovedClock()
    gate = gate_over(FakeMemory(GB), clock)
    passing = asyncio.create_task(gate.wait("a", "a-1"))
    await eventually(lambda: clock.sleeping == 1)

    gate.set_needed(None)

    assert not gate.find_waits("a", "a-1")
    clock.move(FIVE_SECONDS)
    assert await asyncio.wait_for(passing, 5)
