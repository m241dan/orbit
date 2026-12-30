from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import (
    HabitatRuntime,
    KilledForMemory,
    RuntimeFailed,
    StoreFailed,
    TurnMemoryStore,
)
from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.turn_memory import TURN_MEMORY_KEPT, MemoryKill, TurnMemory
from orbit.execution.cancelling import waited_out
from orbit.tracing import AttributeKey, AttributeValue, SpanEventName, current_span

MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class TurnMemoryLog:
    store: TurnMemoryStore
    clock: Clock


@dataclass(frozen=True)
class WatchedTurn:
    """The turn of ``role`` in the workspace ``workspace_id`` running in the container
    ``container_id`` of ``runtime``, ``held`` to that much memory, or none for no limit."""

    workspace_id: str
    role: str
    held: Memory | None
    container_id: str
    runtime: HabitatRuntime


@asynccontextmanager
async def watch_turn_memory(turn: WatchedTurn, log: TurnMemoryLog) -> AsyncIterator[None]:
    """Run the block as ``turn``, then record the memory it used in ``log`` and on the current
    span however the block ends, killed for memory if it raised :class:`KilledForMemory`; a
    failure to read or record it is noted on the span, never raised."""
    started_at = log.clock()
    try:
        yield
    except BaseException as error:
        await waited_out(_keep_turn_memory(turn, log, started_at, _tell_kill(error)))
        raise
    await waited_out(_keep_turn_memory(turn, log, started_at, "not_killed"))


def _tell_kill(error: BaseException) -> MemoryKill:
    return "killed" if isinstance(error, KilledForMemory) else "not_killed"


async def _keep_turn_memory(
    turn: WatchedTurn, log: TurnMemoryLog, started_at: datetime, killed: MemoryKill
) -> None:
    peaks = await _read_peaks(turn)
    if peaks is None:
        return
    memory = TurnMemory(
        turn.workspace_id, turn.role, started_at, log.clock() - started_at, turn.held, peaks, killed
    )
    current_span().set_attributes(describe_turn_memory(memory))
    try:
        await log.store.record_turn_memory(memory, TURN_MEMORY_KEPT)
    except StoreFailed as error:
        current_span().event(
            SpanEventName.TURN_MEMORY_UNRECORDED, {AttributeKey.ERROR_MESSAGE: str(error)}
        )


async def _read_peaks(turn: WatchedTurn) -> MemoryPeaks | None:
    try:
        return await turn.runtime.read_memory_use(turn.container_id)
    except RuntimeFailed as error:
        current_span().event(
            SpanEventName.TURN_MEMORY_UNREAD, {AttributeKey.ERROR_MESSAGE: str(error)}
        )
        return None


def describe_turn_memory(memory: TurnMemory) -> dict[str, AttributeValue]:
    held = {} if memory.held is None else {AttributeKey.TURN_MEMORY_HELD_MB: memory.held.megabytes}
    return {
        AttributeKey.ROLE: memory.role,
        AttributeKey.TURN_MEMORY_MINUTES: memory.duration / MINUTE,
        **held,
        AttributeKey.TURN_MEMORY_ANON_MB: memory.peaks.anon.megabytes,
        AttributeKey.TURN_MEMORY_SWAP_MB: memory.peaks.swap.megabytes,
        AttributeKey.TURN_MEMORY_TIMES_AT_LIMIT: memory.peaks.times_at_limit,
        AttributeKey.TURN_MEMORY_KILLED: memory.killed,
    }
