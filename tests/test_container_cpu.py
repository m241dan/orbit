import asyncio
from collections.abc import AsyncIterator, Sequence
from datetime import timedelta

import pytest

from orbit.agent.application.container_cpu import (
    measure_step_cpu,
    measure_turn_cpu,
    note_step_cpu,
    take_cpu_reading,
)
from orbit.agent.domain.cgroup_cpu import CpuReading, CpuUnread
from orbit.agent.domain.containers import ContainerSpec
from orbit.protocol import AssistantMessage, Event, TurnFinished, TurnStarted
from orbit.tracing import AttributeKey, SpanEventName
from tests.habitat_fakes import EventSpan, FakeBuildRuntime

SECOND = timedelta(seconds=1)

SPEC = ContainerSpec(
    image="localhost/w1:slice",
    user="agent",
    binds=(),
    env={},
    network="none",
    memory=None,
    labels={},
)

STARTED = TurnStarted(turn_id="t1", agent_id="agent-1")

SAID = AssistantMessage(turn_id="t1", text="on it", agent_id="agent-1")

FINISHED = TurnFinished(turn_id="t1", agent_id="agent-1", reason="completed")


class Readings:
    """Reads the next of ``readings`` each time it's called, recording how many it read."""

    def __init__(self, *readings: CpuReading) -> None:
        self.readings = list(readings)
        self.reads = 0

    async def __call__(self) -> CpuReading:
        self.reads += 1
        return self.readings.pop(0)


class Notes:
    def __init__(self) -> None:
        self.noted: list[tuple[str, CpuReading]] = []

    def __call__(self, turn_id: str, used: CpuReading) -> None:
        self.noted.append((turn_id, used))


async def play(*events: Event) -> AsyncIterator[Event]:
    for event in events:
        yield event


async def breaks_after(*events: Event) -> AsyncIterator[Event]:
    for event in events:
        yield event
    raise RuntimeError("the process crashed")


async def pass_on(events: AsyncIterator[Event]) -> Sequence[Event]:
    return [event async for event in events]


async def test_a_reading_taken_gives_the_cpu_the_container_used() -> None:
    runtime = FakeBuildRuntime()
    container_id = (await runtime.start(SPEC)).container_id
    runtime.cpu_usage[container_id] = 2 * SECOND

    assert await take_cpu_reading(runtime, container_id) == 2 * SECOND


async def test_a_reading_the_runtime_fails_is_taken_as_unread_with_its_reason() -> None:
    runtime = FakeBuildRuntime()
    runtime.cpu_failure = "cgroup gone"
    container_id = (await runtime.start(SPEC)).container_id

    assert await take_cpu_reading(runtime, container_id) == CpuUnread("cgroup gone")


async def test_a_turn_is_noted_with_the_cpu_its_container_used_between_its_start_and_finish() -> (
    None
):
    readings, notes = Readings(2 * SECOND, 5 * SECOND), Notes()

    passed = await pass_on(measure_turn_cpu(play(STARTED, SAID, FINISHED), readings, notes))

    assert passed == [STARTED, SAID, FINISHED]
    assert notes.noted == [("t1", 3 * SECOND)]


async def test_a_turn_is_noted_before_its_finish_is_passed_on() -> None:
    readings, notes = Readings(2 * SECOND, 5 * SECOND), Notes()
    seen: list[int] = []

    async for _ in measure_turn_cpu(play(STARTED, FINISHED), readings, notes):
        seen.append(len(notes.noted))

    assert seen == [0, 1]


async def test_a_turn_whose_start_is_unread_is_noted_unread_without_reading_its_end() -> None:
    readings, notes = Readings(CpuUnread("no cpu.stat")), Notes()

    await pass_on(measure_turn_cpu(play(STARTED, FINISHED), readings, notes))

    assert (notes.noted, readings.reads) == ([("t1", CpuUnread("no cpu.stat"))], 1)


async def test_a_turn_open_as_its_events_break_off_is_read_as_they_end() -> None:
    readings, notes = Readings(2 * SECOND, 7 * SECOND), Notes()

    with pytest.raises(RuntimeError):
        await pass_on(measure_turn_cpu(breaks_after(STARTED, SAID), readings, notes))

    assert notes.noted == [("t1", 5 * SECOND)]


async def test_a_turn_open_as_its_events_end_is_read_as_they_end() -> None:
    readings, notes = Readings(2 * SECOND, 4 * SECOND), Notes()

    await pass_on(measure_turn_cpu(play(STARTED, SAID), readings, notes))

    assert notes.noted == [("t1", 2 * SECOND)]


async def test_a_finish_of_a_turn_never_started_reads_and_notes_nothing() -> None:
    readings, notes = Readings(), Notes()

    await pass_on(measure_turn_cpu(play(FINISHED), readings, notes))

    assert (notes.noted, readings.reads) == ([], 0)


async def test_a_step_run_within_note_step_cpu_sets_the_cpu_its_container_used() -> None:
    runtime, span = FakeBuildRuntime(), EventSpan("step")
    container_id = (await runtime.start(SPEC)).container_id
    runtime.cpu_usage[container_id] = 2 * SECOND

    with note_step_cpu(span):
        async with measure_step_cpu(runtime, container_id):
            runtime.cpu_usage[container_id] = 4.5 * SECOND

    assert span.attributes == {AttributeKey.VERIFY_STEP_CPU_SECONDS: 2.5}
    assert (span.events, runtime.cpu_reads) == ([], [container_id, container_id])


async def test_a_step_whose_container_is_gone_at_its_end_notes_why_instead() -> None:
    runtime, span = FakeBuildRuntime(), EventSpan("step")
    container_id = (await runtime.start(SPEC)).container_id

    with note_step_cpu(span):
        async with measure_step_cpu(runtime, container_id):
            await runtime.stop(container_id)

    assert span.attributes == {}
    assert span.events == [
        (SpanEventName.CPU_UNREAD, {AttributeKey.ERROR_MESSAGE: f"no container {container_id}"})
    ]


async def test_a_step_cancelled_still_reads_its_end_and_notes_it() -> None:
    runtime, span = FakeBuildRuntime(), EventSpan("step")
    container_id = (await runtime.start(SPEC)).container_id
    running = asyncio.Event()

    async def run_step() -> None:
        with note_step_cpu(span):
            async with measure_step_cpu(runtime, container_id):
                runtime.cpu_usage[container_id] = 3 * SECOND
                running.set()
                await asyncio.Event().wait()

    step = asyncio.create_task(run_step())
    await asyncio.wait_for(running.wait(), 5)
    step.cancel()
    with pytest.raises(asyncio.CancelledError):
        await step

    assert span.attributes == {AttributeKey.VERIFY_STEP_CPU_SECONDS: 3.0}


async def test_a_step_run_outside_note_step_cpu_reads_nothing() -> None:
    runtime = FakeBuildRuntime()
    container_id = (await runtime.start(SPEC)).container_id

    async with measure_step_cpu(runtime, container_id):
        pass

    assert runtime.cpu_reads == []


async def test_a_refused_read_notes_the_runtimes_reason() -> None:
    runtime, span = FakeBuildRuntime(), EventSpan("step")
    runtime.cpu_failure = "The runner refused: request: Input tag 'cpu_use' found"
    container_id = (await runtime.start(SPEC)).container_id

    with note_step_cpu(span):
        async with measure_step_cpu(runtime, container_id):
            pass

    assert span.attributes == {}
    assert span.events == [
        (
            SpanEventName.CPU_UNREAD,
            {AttributeKey.ERROR_MESSAGE: "The runner refused: request: Input tag 'cpu_use' found"},
        )
    ]
    assert runtime.cpu_reads == [container_id]
