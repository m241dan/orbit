import asyncio
from contextlib import AbstractAsyncContextManager

import pytest

from orbit.agent.application.check_slots import CheckSeat, CheckSlots
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_SIZES
from orbit.agent.domain.memory import (
    NO_MEMORY,
    Memory,
    MemoryGate,
    MemoryHolding,
    MemoryLine,
    MemoryWait,
    convert_megabytes,
)
from tests.memory_fakes import as_pod, as_turn
from tests.waiting import eventually

LIMIT = convert_megabytes(4096)

PLENTY = convert_megabytes(65536)

ROUND = MemoryHolding("last", "round", "lends_nothing")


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


def gated(local_pods: int | None, line: MemoryLine = "as_today") -> ContainerMemory:
    async def find_capacity() -> Memory:
        return PLENTY

    return ContainerMemory(MemoryGate(line, DEFAULT_MEMORY_SIZES, local_pods), find_capacity)


def seat_of(memory: ContainerMemory, workspace_id: str, slots: CheckSlots) -> CheckSeat:
    return CheckSeat(lambda: slots, workspace_id, lambda: "s", lambda: memory, LIMIT)


@pytest.mark.parametrize("line", ["as_today", "pod_room"])
async def test_with_one_local_pod_two_workspaces_checks_take_turns(line: MemoryLine) -> None:
    memory, slots = gated(1, line), CheckSlots(2)
    first = await entered(seat_of(memory, "a", slots).hold("ahead", "t1"))
    second = Held(seat_of(memory, "b", slots).hold("ahead", "t2"))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    assert not second.started.is_set()
    assert slots.taken == 1
    await first.end()
    await asyncio.wait_for(second.started.wait(), 5)
    assert memory.find_waits("b", "s") == ()
    await second.end()


async def test_a_pod_left_without_a_place_waits_for_the_local_pods_places() -> None:
    memory, slots = gated(1), CheckSlots(2)
    first = await entered(seat_of(memory, "a", slots).hold("ahead", "t1"))
    second = Held(seat_of(memory, "b", slots).hold("ahead", "t2"))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    assert memory.find_waits("b", "s") == (MemoryWait("t2", PLENTY - LIMIT, LIMIT, pod_places=1),)
    await first.end()
    await asyncio.wait_for(second.started.wait(), 5)
    await second.end()


async def test_unset_local_pods_leave_a_pods_wait_a_wait_for_memory() -> None:
    memory = ContainerMemory(MemoryGate("as_today", DEFAULT_MEMORY_SIZES, None), find_tight)
    first = await entered(memory.hold("a", "s", None, LIMIT, as_pod("ahead")))
    second = Held(memory.hold("b", "s", "t2", LIMIT, as_pod("ahead")))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    assert memory.find_waits("b", "s") == (MemoryWait("t2", NO_MEMORY, LIMIT),)
    await first.end()
    await asyncio.wait_for(second.started.wait(), 5)
    await second.end()


async def find_tight() -> Memory:
    return LIMIT


async def test_unset_local_pods_let_two_checks_run_at_once_while_memory_allows() -> None:
    memory, slots = gated(None), CheckSlots(2)
    first = await entered(seat_of(memory, "a", slots).hold("ahead", "t1"))
    second = await entered(seat_of(memory, "b", slots).hold("ahead", "t2"))

    assert slots.taken == 2
    await first.end()
    await second.end()


async def test_two_local_pods_let_two_checks_run_and_hold_the_third() -> None:
    memory, slots = gated(2), CheckSlots(0)
    running = [await entered(seat_of(memory, name, slots).hold("ahead")) for name in "ab"]
    third = Held(seat_of(memory, "c", slots).hold("ahead"))
    await eventually(lambda: memory.find_waits("c", "s") != ())

    await running[0].end()
    await asyncio.wait_for(third.started.wait(), 5)
    for holder in (running[1], third):
        await holder.end()


async def test_a_check_borrowing_its_turns_memory_still_waits_for_a_place() -> None:
    memory, slots = gated(1), CheckSlots(2)
    turn = await entered(memory.hold("a", "s", "t1", LIMIT, as_turn("ahead")))
    other = await entered(seat_of(memory, "b", slots).hold("ahead", "t2"))
    check = Held(seat_of(memory, "a", slots).hold("ahead", "t1"))
    await eventually(lambda: memory.find_waits("a", "s") != ())

    assert not check.started.is_set()
    assert slots.taken == 1
    await other.end()
    await asyncio.wait_for(check.started.wait(), 5)
    await check.end()
    await turn.end()


async def test_a_round_and_an_agent_start_beside_a_running_pod_while_another_waits() -> None:
    memory, slots = gated(1, "pod_room"), CheckSlots(0)
    pod = await entered(seat_of(memory, "a", slots).hold("ahead"))
    waiting = Held(seat_of(memory, "b", slots).hold("ahead"))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    background = await entered(memory.hold("c", "r", None, LIMIT, ROUND))
    agent = await entered(memory.hold("c", "s", "t3", LIMIT, as_turn("ahead")))

    for holder in (background, agent, pod):
        await holder.end()
    await asyncio.wait_for(waiting.started.wait(), 5)
    await waiting.end()


async def test_a_pod_cancelled_while_waiting_for_a_place_leaves_holding_nothing() -> None:
    memory, slots = gated(1), CheckSlots(0)
    pod = await entered(seat_of(memory, "a", slots).hold("ahead"))
    waiting = Held(seat_of(memory, "b", slots).hold("ahead"))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    waiting.task.cancel()
    await asyncio.gather(waiting.task, return_exceptions=True)
    await pod.end()

    assert memory.find_waits("b", "s") == ()
    later = await entered(seat_of(memory, "c", slots).hold("ahead"))
    await later.end()


async def test_a_pod_dropped_from_the_line_gives_its_place_to_the_next() -> None:
    memory, slots = gated(1), CheckSlots(0)
    pod = await entered(seat_of(memory, "a", slots).hold("ahead"))
    dropped = Held(seat_of(memory, "b", slots).hold("ahead"))
    await eventually(lambda: memory.find_waits("b", "s") != ())
    later = Held(seat_of(memory, "c", slots).hold("ahead"))
    await eventually(lambda: memory.find_waits("c", "s") != ())

    seat_of(memory, "b", slots).drop()
    await asyncio.gather(dropped.task, return_exceptions=True)
    await pod.end()

    await asyncio.wait_for(later.started.wait(), 5)
    assert dropped.task.cancelled()
    await later.end()


@pytest.mark.parametrize("capacity", ["known", "unknown"])
async def test_pods_without_a_memory_limit_still_count(capacity: str) -> None:
    gate = MemoryGate("as_today", DEFAULT_MEMORY_SIZES, 1)
    memory = gated(1) if capacity == "known" else ContainerMemory(gate)
    first = await entered(memory.hold("a", "s", None, None, as_pod("ahead")))
    second = Held(memory.hold("b", "s", None, LIMIT, as_pod("ahead")))
    await eventually(lambda: memory.find_waits("b", "s") != ())

    await first.end()
    await asyncio.wait_for(second.started.wait(), 5)
    await second.end()


async def test_unset_local_pods_leave_unlimited_pods_ungated() -> None:
    memory = ContainerMemory(MemoryGate("as_today", DEFAULT_MEMORY_SIZES, None))
    holders = [await entered(memory.hold(name, "s", None, LIMIT, as_pod("ahead"))) for name in "ab"]

    for holder in holders:
        await holder.end()
