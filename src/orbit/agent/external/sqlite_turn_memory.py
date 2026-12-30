import sqlite3
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import Any

from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.turn_memory import TURN_MEMORY_KEPT, MemoryKill, TurnMemory
from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.sqlite_usage import stored_time

_COLUMNS = """workspace_id, role, started_at, seconds, held_bytes, highest_anon_bytes,
    highest_swap_bytes, times_at_limit, killed"""

_TRIM = """DELETE FROM turn_memory WHERE workspace_id = ?1 AND id NOT IN (
    SELECT id FROM turn_memory WHERE workspace_id = ?1 ORDER BY id DESC LIMIT ?2)"""


def record(connection: sqlite3.Connection, memory: TurnMemory) -> None:
    with transaction(connection):
        connection.execute(
            f"INSERT INTO turn_memory ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                memory.workspace_id,
                memory.role,
                stored_time(memory.started_at),
                memory.duration.total_seconds(),
                None if memory.held is None else memory.held.bytes,
                memory.peaks.anon.bytes,
                memory.peaks.swap.bytes,
                memory.peaks.times_at_limit,
                memory.killed,
            ),
        )
        connection.execute(_TRIM, (memory.workspace_id, TURN_MEMORY_KEPT))


def list_turns(connection: sqlite3.Connection, workspace_ids: Collection[str]) -> list[TurnMemory]:
    wanted = sorted(workspace_ids)
    marks = ", ".join("?" for _ in wanted)
    rows = connection.execute(
        f"SELECT {_COLUMNS} FROM turn_memory WHERE workspace_id IN ({marks}) ORDER BY id", wanted
    )
    return [_decode(row) for row in rows]


def _decode(row: Sequence[Any]) -> TurnMemory:
    workspace_id, role, started_at, seconds, held, anon, swap, times_at_limit, killed = row
    return TurnMemory(
        workspace_id=str(workspace_id),
        role=str(role),
        started_at=datetime.fromisoformat(str(started_at)),
        duration=timedelta(seconds=float(seconds)),
        held=None if held is None else Memory(int(held)),
        peaks=MemoryPeaks(Memory(int(anon)), Memory(int(swap)), int(times_at_limit)),
        killed=_decode_kill(str(killed)),
    )


def _decode_kill(text: str) -> MemoryKill:
    return "killed" if text == "killed" else "not_killed"
