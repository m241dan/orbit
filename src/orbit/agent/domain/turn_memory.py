from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import Memory
from orbit.protocol import MemoryUse, RoleMemoryUse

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


@dataclass(frozen=True)
class RoleMemory:
    """The memory the ``turns`` of ``role`` used: the ``typical`` (median) and ``highest`` of
    their highest ``anon``, the size its latest turn ``held``, none for no limit, and how many
    were killed for memory, its ``kills``."""

    role: str
    turns: int
    typical: Memory
    highest: Memory
    held: Memory | None
    kills: int


def summarize_turn_memory(turns: Sequence[TurnMemory]) -> tuple[RoleMemory, ...]:
    """One :class:`RoleMemory` for each role of ``turns``, oldest first, sorted by role."""
    roles = sorted({turn.role for turn in turns})
    return tuple(
        _summarize_role(role, [turn for turn in turns if turn.role == role]) for role in roles
    )


def _summarize_role(role: str, turns: Sequence[TurnMemory]) -> RoleMemory:
    highest_anons = sorted(turn.peaks.anon for turn in turns)
    return RoleMemory(
        role=role,
        turns=len(turns),
        typical=_find_median(highest_anons),
        highest=highest_anons[-1],
        held=turns[-1].held,
        kills=sum(1 for turn in turns if turn.killed == "killed"),
    )


def _find_median(ordered: Sequence[Memory]) -> Memory:
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return Memory((ordered[middle - 1].bytes + ordered[middle].bytes) // 2)


def show_memory_use(workspace_id: str, turns: Sequence[TurnMemory]) -> MemoryUse:
    return MemoryUse(
        workspace_id=workspace_id,
        roles=tuple(_show_role(role) for role in summarize_turn_memory(turns)),
    )


def _show_role(role: RoleMemory) -> RoleMemoryUse:
    return RoleMemoryUse(
        role=role.role,
        turns=role.turns,
        typical_mb=role.typical.megabytes,
        highest_mb=role.highest.megabytes,
        held_mb=None if role.held is None else role.held.megabytes,
        kills=role.kills,
    )
