from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from functools import partial
from typing import Any

from orbit.agent.application.ports import HabitatRuntime, RuntimeFailed
from orbit.agent.domain.cgroup_cpu import CpuReading, CpuUnread, measure_cpu_use
from orbit.execution.cancelling import waited_out
from orbit.protocol import Event, TurnFinished, TurnStarted
from orbit.tracing import AttributeKey, Span, SpanEventName

CpuRead = Callable[[], Coroutine[Any, Any, CpuReading]]

CpuNote = Callable[[CpuReading], None]

TurnCpuNote = Callable[[str, CpuReading], None]
"""Tells the id of a turn and the CPU time its container used over it, or why that's unread."""

_step_cpu_note: ContextVar[CpuNote | None] = ContextVar("orbit_step_cpu_note", default=None)


async def take_cpu_reading(runtime: HabitatRuntime, container_id: str) -> CpuReading:
    try:
        return await runtime.read_cpu_use(container_id)
    except RuntimeFailed as error:
        return CpuUnread(str(error))


def note_cpu_use(span: Span, key: str, used: CpuReading) -> None:
    """Set ``used`` on ``span`` as ``key``, in seconds, or, when it's unread, add an
    ``orbit.cpu.unread`` event saying why."""
    if isinstance(used, CpuUnread):
        span.event(SpanEventName.CPU_UNREAD, {AttributeKey.ERROR_MESSAGE: used.reason})
        return
    span.set_attributes({key: used.total_seconds()})


async def measure_since(start: CpuReading, read: CpuRead) -> CpuReading:
    """The CPU time used since ``start``, read again with ``read`` even when this is cancelled;
    it isn't read again when ``start`` is unread."""
    if isinstance(start, CpuUnread):
        return start
    return measure_cpu_use(start, await waited_out(read()))


@contextmanager
def note_step_cpu(span: Span) -> Iterator[None]:
    """Have the step run in a container within the block note the CPU time it used on ``span``."""
    token = _step_cpu_note.set(partial(note_cpu_use, span, AttributeKey.VERIFY_STEP_CPU_SECONDS))
    try:
        yield
    finally:
        _step_cpu_note.reset(token)


@asynccontextmanager
async def measure_step_cpu(runtime: HabitatRuntime, container_id: str) -> AsyncIterator[None]:
    """Run the block as a step in the container ``container_id`` of ``runtime``, noting the CPU
    time the container used over it however the block ends, when :func:`note_step_cpu` asks
    for it; reading nothing otherwise. A reading that fails is noted, never raised."""
    note = _step_cpu_note.get()
    if note is None:
        yield
        return
    read = partial(take_cpu_reading, runtime, container_id)
    start = await read()
    try:
        yield
    finally:
        note(await measure_since(start, read))


async def measure_turn_cpu(
    events: AsyncIterator[Event], read: CpuRead, note: TurnCpuNote
) -> AsyncGenerator[Event]:
    """``events``, with the CPU time each turn among them used told to ``note``: read with
    ``read`` as its ``TurnStarted`` comes and as its ``TurnFinished`` does, before either is
    passed on, and for a turn still open as ``events`` end, however they end, as they end."""
    open_turns: Mapping[str, CpuReading] = {}
    try:
        async for event in events:
            open_turns = await _follow_turns(event, open_turns, read, note)
            yield event
    finally:
        for turn_id, start in open_turns.items():
            note(turn_id, await measure_since(start, read))


async def _follow_turns(
    event: Event, open_turns: Mapping[str, CpuReading], read: CpuRead, note: TurnCpuNote
) -> Mapping[str, CpuReading]:
    if isinstance(event, TurnStarted):
        return {**open_turns, event.turn_id: await read()}
    if isinstance(event, TurnFinished) and event.turn_id in open_turns:
        note(event.turn_id, await measure_since(open_turns[event.turn_id], read))
        return {turn_id: start for turn_id, start in open_turns.items() if turn_id != event.turn_id}
    return open_turns
