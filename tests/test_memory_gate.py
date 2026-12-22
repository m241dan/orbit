"""The memory gate a coder or a check run passes before it starts: it lets runs through while
enough memory is free, or no gate or reading is set, and otherwise holds them, reading again
every 5 seconds with no timeout, until there's enough or their wait is dropped or cancelled."""

import asyncio
from datetime import timedelta

from orbit.agent.application.container_memory import UNLIMITED
from orbit.agent.application.memory_gate import UNGATED, MemoryGate, MemorySeat
from orbit.agent.domain.memory import Memory, MemoryWait
from tests.memory_fakes import GB, FakeMemory, MovedClock, wait_in_bytes
from tests.waiting import eventually

FIVE_SECONDS = timedelta(seconds=5)


def gate_over(memory: FakeMemory, clock: MovedClock, needed: int | None = 2 * GB) -> MemoryGate:
    """A gate reading ``memory``, sleeping on ``clock``, needing ``needed`` bytes free."""
    gate = MemoryGate(memory.read, clock.sleep)
    gate.set_needed(None if needed is None else Memory(bytes=needed))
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

    assert gate.find_waits("a", "a-1") == (wait_in_bytes("t1", int(1.2 * GB), 2 * GB),)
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
        (wait_in_bytes(None, GB, 2 * GB),),
        (wait_in_bytes(None, int(1.5 * GB), 2 * GB),),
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
    await eventually(lambda: bool(gate.find_waits("b", "b-1")) and clock.sleeping == 1)

    gate.drop("a")

    assert not await asyncio.wait_for(in_a, 5)
    assert not in_b.done()
    gate.drop("b", "b-2")
    assert clock.sleeping == 1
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
    seat = MemorySeat(lambda: gate, "a", lambda: session, lambda: UNLIMITED)
    passing = asyncio.create_task(seat.wait("t1"))
    await eventually(lambda: clock.sleeping == 1)

    assert seat.waits == (wait_in_bytes("t1", GB, 2 * GB),)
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


async def waiting(gate: MemoryGate, count: int) -> list[asyncio.Task[bool]]:
    """``count`` runs of workspace ``a``'s session waiting at ``gate``, asked for by ``t0`` on."""
    runs = [asyncio.create_task(gate.wait("a", "a-1", f"t{index}")) for index in range(count)]
    await eventually(lambda: len(gate.find_waits("a", "a-1")) == count)
    return runs


async def stopped(runs: list[asyncio.Task[bool]]) -> None:
    """Cancel ``runs`` and wait for them to end."""
    for run in runs:
        run.cancel()
    await asyncio.gather(*runs, return_exceptions=True)


async def test_many_runs_waiting_share_one_reading_and_one_change_per_recheck() -> None:
    memory, clock = FakeMemory(GB), MovedClock()
    gate = gate_over(memory, clock)
    runs = await waiting(gate, 20)
    await slept(clock, 1)
    changes: list[int] = []
    gate.changed = lambda: changes.append(memory.reads)
    reads = memory.reads

    memory.free = int(1.5 * GB)
    clock.move(FIVE_SECONDS)
    await slept(clock, 2)

    assert memory.reads == reads + 1
    assert changes == [reads + 1]
    assert {wait.free.bytes for wait in gate.find_waits("a", "a-1")} == {int(1.5 * GB)}
    await stopped(runs)


async def test_a_reading_that_moves_less_than_a_tenth_of_a_gb_notes_no_change() -> None:
    memory, clock = FakeMemory(1_200_000_000), MovedClock()
    gate = gate_over(memory, clock)
    runs = await waiting(gate, 3)
    changes: list[tuple[MemoryWait, ...]] = []
    gate.changed = lambda: changes.append(gate.find_waits("a", "a-1"))
    for sleeps, free in enumerate((1_234_567_890, 1_170_001_024, 1_249_000_000), start=1):
        await slept(clock, sleeps)
        memory.free = free
        clock.move(FIVE_SECONDS)
    await slept(clock, 4)

    assert changes == []
    assert {wait.free.bytes for wait in gate.find_waits("a", "a-1")} == {1_200_000_000}
    await stopped(runs)


async def test_a_reading_with_enough_free_lets_every_run_through_with_one_change() -> None:
    memory, clock = FakeMemory(GB), MovedClock()
    gate = gate_over(memory, clock)
    runs = await waiting(gate, 3)
    await slept(clock, 1)
    changes: list[tuple[MemoryWait, ...]] = []
    gate.changed = lambda: changes.append(gate.find_waits("a", "a-1"))

    memory.free = 2 * GB
    clock.move(FIVE_SECONDS)

    assert await asyncio.wait_for(asyncio.gather(*runs), 5) == [True, True, True]
    assert changes == [()]
    assert clock.sleeping == 0


async def test_an_unreadable_reading_lets_every_run_through() -> None:
    memory, clock = FakeMemory(GB), MovedClock()
    gate = gate_over(memory, clock)
    runs = await waiting(gate, 2)
    await slept(clock, 1)

    memory.free = None
    clock.move(FIVE_SECONDS)

    assert await asyncio.wait_for(asyncio.gather(*runs), 5) == [True, True]


async def test_a_run_dropped_before_a_reading_with_enough_free_doesnt_pass_with_the_rest() -> None:
    memory, clock = FakeMemory(GB), MovedClock()
    gate = gate_over(memory, clock)
    first, second = await waiting(gate, 2)
    await slept(clock, 1)

    memory.free = 3 * GB
    clock.move(FIVE_SECONDS)
    gate.drop("a", "a-1", "t0")

    assert not await asyncio.wait_for(first, 5)
    assert await asyncio.wait_for(second, 5)


async def test_the_reading_stops_once_the_last_run_waiting_leaves_and_starts_for_the_next() -> None:
    memory, clock = FakeMemory(GB), MovedClock()
    gate = gate_over(memory, clock)
    runs = await waiting(gate, 2)
    await slept(clock, 1)

    await stopped(runs[:1])
    assert clock.sleeping == 1
    await stopped(runs[1:])
    assert clock.sleeping == 0
    reads = memory.reads
    clock.move(FIVE_SECONDS)
    assert memory.reads == reads

    later = asyncio.create_task(gate.wait("a", "a-1"))
    await slept(clock, 2)
    memory.free = 2 * GB
    clock.move(FIVE_SECONDS)
    assert await asyncio.wait_for(later, 5)


async def test_a_reading_that_fails_ends_every_wait_with_its_error() -> None:
    clock = MovedClock()
    readings = iter((GB, GB))

    def read() -> Memory | None:
        """``GB`` for each run's first reading, then failing."""
        found = next(readings, None)
        if found is None:
            raise OSError("meminfo vanished")
        return Memory(bytes=found)

    gate = MemoryGate(read, clock.sleep)
    gate.set_needed(Memory(bytes=2 * GB))
    runs = [asyncio.create_task(gate.wait("a", "a-1")) for _ in range(2)]
    await slept(clock, 1)

    clock.move(FIVE_SECONDS)
    outcomes = await asyncio.wait_for(asyncio.gather(*runs, return_exceptions=True), 5)

    assert [type(outcome) for outcome in outcomes] == [OSError, OSError]
    assert not gate.find_waits("a", "a-1")
