import asyncio
from dataclasses import dataclass
from datetime import timedelta

import pytest

from orbit.agent.application.ports import KilledForMemory
from orbit.agent.application.turn_memory import TurnMemoryLog, WatchedTurn, watch_turn_memory
from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.turn_memory import TURN_MEMORY_KEPT
from orbit.tracing import use_span
from tests.agent_fakes import START, FakeStore
from tests.background_fakes import FakeClock
from tests.habitat_fakes import EventSpan, FakeBuildRuntime

PEAKS = MemoryPeaks(convert_megabytes(1800), convert_megabytes(64), 4)

SPEC = ContainerSpec(
    image="slice", user="agent", binds=(), env={}, network="none", memory=None, labels={}
)


@dataclass(frozen=True)
class Watched:
    turn: WatchedTurn
    log: TurnMemoryLog
    clock: FakeClock
    runtime: FakeBuildRuntime
    store: FakeStore


async def watched(held_mb: int | None = 3000) -> Watched:
    runtime = FakeBuildRuntime()
    runtime.memory_use = PEAKS
    container_id = (await runtime.start(SPEC)).container_id
    held = None if held_mb is None else convert_megabytes(held_mb)
    store, clock = FakeStore(), FakeClock(START)
    turn = WatchedTurn("w1", "coder", held, container_id, runtime)
    return Watched(turn, TurnMemoryLog(store, clock), clock, runtime, store)


async def test_the_span_carries_the_turns_memory_and_nothing_of_what_it_ran() -> None:
    watch = await watched()
    span = EventSpan("turn")

    with use_span(span):
        async with watch_turn_memory(watch.turn, watch.log):
            watch.clock.move_on(timedelta(minutes=1, seconds=30))

    assert span.attributes == {
        "orbit.role": "coder",
        "orbit.turn_memory.minutes": 1.5,
        "orbit.turn_memory.held_mb": 3000,
        "orbit.turn_memory.highest_anon_mb": 1800,
        "orbit.turn_memory.highest_swap_mb": 64,
        "orbit.turn_memory.times_at_limit": 4,
        "orbit.turn_memory.killed": "not_killed",
    }
    assert span.events == []


async def test_an_unlimited_turn_leaves_its_size_off_the_span() -> None:
    watch = await watched(held_mb=None)
    span = EventSpan("turn")

    with use_span(span):
        async with watch_turn_memory(watch.turn, watch.log):
            pass

    assert "orbit.turn_memory.held_mb" not in span.attributes
    assert [memory.held for memory in watch.store.turn_memory] == [None]


async def test_a_turn_is_recorded_keeping_orbits_number_of_turns() -> None:
    watch = await watched()

    async with watch_turn_memory(watch.turn, watch.log):
        pass

    assert watch.store.turn_memory_kept == TURN_MEMORY_KEPT


async def test_a_kill_for_memory_is_raised_on_and_recorded_killed() -> None:
    watch = await watched()
    span = EventSpan("turn")

    with use_span(span), pytest.raises(KilledForMemory):
        async with watch_turn_memory(watch.turn, watch.log):
            raise KilledForMemory("killed")

    assert span.attributes["orbit.turn_memory.killed"] == "killed"
    assert [memory.killed for memory in watch.store.turn_memory] == ["killed"]


async def test_a_cancelled_turn_still_records_its_memory() -> None:
    watch = await watched()
    entered = asyncio.Event()

    async def hang() -> None:
        async with watch_turn_memory(watch.turn, watch.log):
            entered.set()
            await asyncio.Future()

    watching = asyncio.create_task(hang())
    await asyncio.wait_for(entered.wait(), 5)
    watching.cancel()
    with pytest.raises(asyncio.CancelledError):
        await watching

    assert [memory.killed for memory in watch.store.turn_memory] == ["not_killed"]


async def test_a_read_that_fails_is_noted_on_the_span_and_nothing_is_recorded() -> None:
    watch = await watched()
    watch.runtime.memory_failure = "The runner isn't answering"
    span = EventSpan("turn")

    with use_span(span):
        async with watch_turn_memory(watch.turn, watch.log):
            pass

    assert span.events == [
        ("orbit.habitat.turn_memory_unread", {"error": "The runner isn't answering"})
    ]
    assert (span.attributes, watch.store.turn_memory) == ({}, ())


async def test_a_record_that_fails_is_noted_on_the_span_raising_nothing() -> None:
    watch = await watched()
    watch.store.turn_memory_failure = "the disk is full"
    span = EventSpan("turn")

    with use_span(span):
        async with watch_turn_memory(watch.turn, watch.log):
            pass

    assert span.events == [("orbit.habitat.turn_memory_unrecorded", {"error": "the disk is full"})]
    assert span.attributes["orbit.turn_memory.highest_anon_mb"] == 1800
