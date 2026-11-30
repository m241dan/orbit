"""Slots: taken first come, first served under a cap, and a seat's hold always giving its slot
back."""

import asyncio

import pytest

from orbit.execution.slots import Seat, Slots


async def waiting(slots: Slots, group: str, member: str = "m") -> asyncio.Task[bool]:
    """A task taking a slot for ``group``'s ``member``, waiting in line by now."""
    task = asyncio.create_task(slots.acquire(group, member))
    await asyncio.sleep(0)
    assert slots.position(group, member) is not None
    return task


def seat_of(slots: Slots, group: str, member: str = "m") -> Seat:
    """A seat at ``slots`` for ``group``'s ``member``."""
    return Seat(lambda: slots, group, lambda: member)


async def test_waiters_are_granted_slots_in_the_order_they_asked() -> None:
    slots = Slots(1)
    await slots.acquire("a", "m")
    b = await waiting(slots, "b")
    c = await waiting(slots, "c")

    slots.release()
    assert await b
    assert not c.done()
    slots.release()
    assert await c


async def test_a_cap_of_zero_never_waits() -> None:
    seat = seat_of(Slots(0), "a")

    async with seat.hold(), seat.hold(), seat.hold():
        assert seat.busy == 3
        assert seat.open


async def test_raising_the_cap_grants_those_waiting() -> None:
    changes: list[None] = []
    slots = Slots(1, lambda: changes.append(None))
    await slots.acquire("a", "m")
    b = await waiting(slots, "b")

    slots.cap(0)

    assert await b
    assert len(changes) == 2  # One joined the line and left it.


async def test_a_wait_dropped_ends_without_a_slot() -> None:
    slots = Slots(1)
    seat = seat_of(slots, "b")
    await slots.acquire("a", "m")
    held = asyncio.create_task(seat.acquire("t1"))
    await asyncio.sleep(0)

    assert (seat.position, seat.waiting, seat.open) == (1, 1, False)
    assert slots.find_askers("b", "m") == ((1, "t1"),)
    seat.drop()
    assert not await held
    assert seat.busy == 1


async def test_a_hold_whose_place_is_dropped_ends_cancelled_running_nothing() -> None:
    slots = Slots(1)
    seat = seat_of(slots, "b")
    ran: list[str] = []

    async def hold() -> None:
        async with seat.hold():
            ran.append("block")

    await slots.acquire("a", "m")
    held = asyncio.create_task(hold())
    await asyncio.sleep(0)
    seat.drop()

    with pytest.raises(asyncio.CancelledError):
        await held
    assert ran == []
    assert slots.taken == 1


async def test_a_hold_gives_its_slot_back_when_the_block_raises() -> None:
    slots = Slots(1)
    seat = seat_of(slots, "a")

    with pytest.raises(RuntimeError):
        async with seat.hold():
            raise RuntimeError

    assert slots.taken == 0


async def test_a_hold_cancelled_in_its_block_gives_its_slot_back() -> None:
    slots = Slots(1)
    seat = seat_of(slots, "a")
    entered = asyncio.Event()

    async def hold() -> None:
        async with seat.hold():
            entered.set()
            await asyncio.Event().wait()

    held = asyncio.create_task(hold())
    await entered.wait()
    held.cancel()

    with pytest.raises(asyncio.CancelledError):
        await held
    assert slots.taken == 0


async def test_a_hold_cancelled_in_line_leaves_it() -> None:
    slots = Slots(1)
    seat = seat_of(slots, "b")
    await slots.acquire("a", "m")

    async def hold() -> None:
        async with seat.hold():
            pass  # Never reached: cancelled in line.

    held = asyncio.create_task(hold())
    await asyncio.sleep(0)
    held.cancel()

    with pytest.raises(asyncio.CancelledError):
        await held
    assert (slots.waiting, slots.taken) == (0, 1)
