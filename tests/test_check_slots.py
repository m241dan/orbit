"""Check runs' slots shared across workspaces: taken first come, first served, held for a block
and always given back, the memory gate passed once the slot is held."""

import asyncio

import pytest

from orbit.agent.application.check_slots import BACKGROUND, UNCAPPED, CheckSeat, CheckSlots
from orbit.agent.application.memory_gate import MemoryGate
from orbit.agent.domain.activity import CheckPlace
from orbit.agent.domain.memory import Memory
from tests.memory_fakes import GB, FakeMemory, MovedClock
from tests.waiting import eventually


async def waiting(slots: CheckSlots, workspace: str, session: str = "s") -> asyncio.Task[bool]:
    """A task taking a slot for ``workspace``'s ``session``, waiting in line by now."""
    task = asyncio.create_task(slots.acquire(workspace, session))
    await asyncio.sleep(0)
    assert slots.position(workspace, session) is not None
    return task


async def test_two_take_slots_at_once_and_a_third_waits_until_one_is_given_back() -> None:
    slots = CheckSlots(2)

    assert await slots.acquire("a", "s")
    assert await slots.acquire("b", "s")
    third = await waiting(slots, "c")
    assert slots.position("c", "s") == 1
    slots.release()
    assert await third
    assert slots.taken == 2


async def test_no_cap_never_waits() -> None:
    slots = CheckSlots(0)

    for _ in range(10):
        assert await slots.acquire("a", "s")

    assert slots.open


async def test_dropping_a_workspace_removes_its_places() -> None:
    slots = CheckSlots(1)
    await slots.acquire("a", "s")
    first, second = await waiting(slots, "b", "s"), await waiting(slots, "b", BACKGROUND)
    slots.drop("b")

    assert not await first
    assert not await second
    assert slots.waiting == 0


def seat_of(slots: CheckSlots, workspace: str, session: str = "s") -> CheckSeat:
    return CheckSeat(lambda: slots, workspace, lambda: session)


async def test_a_seat_holds_a_slot_for_its_block_and_gives_it_back() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "a")

    async with seat.hold():
        assert seat.busy == 1
    assert slots.taken == 0


async def test_a_seat_gives_its_slot_back_when_the_block_fails() -> None:
    slots = CheckSlots(1)

    with pytest.raises(RuntimeError):
        async with seat_of(slots, "a").hold():
            raise RuntimeError("the step broke")
    assert slots.taken == 0


async def test_a_seat_waits_in_line_saying_where() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    entered = asyncio.Event()

    async def hold() -> None:
        async with seat.hold():
            entered.set()

    await slots.acquire("a", "s")
    held = asyncio.create_task(hold())
    await asyncio.sleep(0)

    assert seat.position == 1
    slots.release()
    await held
    assert entered.is_set()
    assert seat.position is None
    assert slots.taken == 0


async def test_a_seat_whose_place_is_dropped_ends_cancelled_running_nothing() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    ran: list[str] = []

    async def hold() -> None:
        async with seat.hold():
            ran.append("step")

    await slots.acquire("a", "s")
    held = asyncio.create_task(hold())
    await asyncio.sleep(0)
    seat.drop()

    with pytest.raises(asyncio.CancelledError):
        await held
    assert ran == []
    assert slots.taken == 1


async def test_a_seat_whose_wait_for_memory_is_dropped_ends_cancelled_giving_its_slot_back() -> (
    None
):
    slots, clock = CheckSlots(1), MovedClock()
    gate = MemoryGate(FakeMemory(GB).read, clock.sleep)
    gate.set_needed(Memory(bytes=2 * GB))
    seat = CheckSeat(lambda: slots, "b", lambda: "s", lambda: gate)
    ran: list[str] = []

    async def hold() -> None:
        async with seat.hold("t1"):
            ran.append("step")

    held = asyncio.create_task(hold())
    await eventually(lambda: clock.sleeping == 1)
    assert slots.taken == 1
    seat.drop()

    with pytest.raises(asyncio.CancelledError):
        await held
    assert ran == []
    assert slots.taken == 0


async def test_the_uncapped_seat_never_waits() -> None:
    async with UNCAPPED.hold(), UNCAPPED.hold():
        assert UNCAPPED.position is None


async def test_a_seats_places_say_which_task_waits_in_each_in_line_order() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    await slots.acquire("a", "s")
    lane = asyncio.create_task(seat.acquire("t4"))
    other = await waiting(slots, "c")
    work = asyncio.create_task(seat.acquire("t1"))
    await asyncio.sleep(0)

    assert seat.places == (CheckPlace("t4", 1), CheckPlace("t1", 3))
    seat.drop()
    assert not await lane
    assert not await work
    slots.drop("c")
    assert not await other


async def test_a_place_no_task_asked_for_has_no_task() -> None:
    slots = CheckSlots(1)
    seat = seat_of(slots, "b")
    await slots.acquire("a", "s")
    held = asyncio.create_task(seat.acquire())
    await asyncio.sleep(0)

    assert seat.places == (CheckPlace(None, 1),)
    seat.drop()
    assert not await held
