from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import Memory

TURN_MEMORY_KEPT = 1000

MemoryKill = Literal["killed", "not_killed"]


@dataclass(frozen=True)
class TurnMemory:
    """The memory an agent's turn in ``role`` used: started at ``started_at`` and lasting
    ``duration``, in a container ``held`` to that much memory, or none for no limit."""

    workspace_id: str
    role: str
    started_at: datetime
    duration: timedelta
    held: Memory | None
    peaks: MemoryPeaks
    killed: MemoryKill


def trim_turn_memory(turns: Sequence[TurnMemory], workspace_id: str) -> tuple[TurnMemory, ...]:
    """``turns``, oldest first, without those of the workspace ``workspace_id`` older than its
    newest :data:`TURN_MEMORY_KEPT`."""
    own = [index for index, turn in enumerate(turns) if turn.workspace_id == workspace_id]
    dropped = frozenset(own[: max(0, len(own) - TURN_MEMORY_KEPT)])
    return tuple(turn for index, turn in enumerate(turns) if index not in dropped)
