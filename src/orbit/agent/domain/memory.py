from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, assert_never, get_args

from orbit.agent.domain.verification import SetVisibility
from orbit.protocol import ARBITER, SCENARIO_WRITER
from orbit.protocol.models import WorkspaceLevel

_BYTES_PER_MEGABYTE = 1024 * 1024

_BYTES_PER_KIBIBYTE = 1024


@dataclass(frozen=True, order=True)
class Memory:
    bytes: int

    @property
    def megabytes(self) -> int:
        return self.bytes // _BYTES_PER_MEGABYTE

    def __add__(self, other: Memory) -> Memory:
        return Memory(bytes=self.bytes + other.bytes)

    def __sub__(self, other: Memory) -> Memory:
        return Memory(bytes=self.bytes - other.bytes)

    def __neg__(self) -> Memory:
        return Memory(bytes=-self.bytes)


NO_MEMORY = Memory(bytes=0)


def convert_kibibytes(kibibytes: int) -> Memory:
    return Memory(bytes=kibibytes * _BYTES_PER_KIBIBYTE)


def convert_megabytes(megabytes: int) -> Memory:
    return Memory(bytes=megabytes * _BYTES_PER_MEGABYTE)


@dataclass(frozen=True)
class MemorySizes:
    pod: Memory | None
    agent: Memory | None
    reader: Memory | None


def choose_turn_memory(level: WorkspaceLevel, sizes: MemorySizes) -> Memory | None:
    match level:
        case "none" | "read":
            return sizes.reader
        case "write":
            return sizes.agent
        case "shell":
            return sizes.pod
        case _:
            assert_never(level)


def name_memory_setting(level: WorkspaceLevel) -> str:
    match level:
        case "none" | "read":
            return "reader_memory_mb"
        case "write":
            return "agent_memory_mb"
        case "shell":
            return "memory_mb"
        case _:
            assert_never(level)


def word_memory_kill(level: WorkspaceLevel, sizes: MemorySizes) -> str:
    limit = choose_turn_memory(level, sizes)
    if limit is None:
        return "The machine ran out of memory, and the agent was stopped."
    return (
        f"The agent ran out of its {limit.megabytes} MB of memory and was stopped."
        f" Raise {name_memory_setting(level)} under [habitats] in Orbit's config.toml"
        " to give it more."
    )


def word_resume_failure(level: WorkspaceLevel, sizes: MemorySizes, reason: str) -> str:
    return (
        f"{word_memory_kill(level, sizes)} Orbit couldn't resume it after it ran out of memory:"
        f" {reason}"
    )


def word_memory_restart(agent_id: str) -> str:
    return f"{agent_id} ran out of memory and was restarted, its conversation and files kept."


AfterMemoryKill = Literal["resume", "fail"]

MEMORY_RESTARTS = 1


def choose_after_memory_kill(kills: int) -> AfterMemoryKill:
    return "resume" if kills <= MEMORY_RESTARTS else "fail"


@dataclass(frozen=True)
class MemoryWait:
    task_id: str | None
    free: Memory
    needed: Memory


MemoryRank = Literal["ahead", "behind", "last"]

MEMORY_RANKS: tuple[MemoryRank, ...] = get_args(MemoryRank)

SeatedWork = Literal[
    "verify", "proof", "proof_variant", "tree_setup", "habitat_proof", "pair_integration"
]

BEHIND_ROLES = frozenset({SCENARIO_WRITER, ARBITER})


@dataclass(frozen=True)
class MemoryNeed:
    limit: Memory
    rank: MemoryRank


def choose_turn_rank(role: str) -> MemoryRank:
    return "behind" if role in BEHIND_ROLES else "ahead"


def choose_set_rank(visibility: SetVisibility) -> MemoryRank:
    return "behind" if visibility == "hidden" else "ahead"


def choose_work_rank(work: SeatedWork) -> MemoryRank:
    match work:
        case (
            "verify"
            | "proof"
            | "proof_variant"
            | "tree_setup"
            | "habitat_proof"
            | "pair_integration"
        ):
            return "ahead"
        case _:
            assert_never(work)


def can_take_memory(capacity: Memory, reserved: Memory, needed: Memory) -> bool:
    return capacity - reserved >= needed or (reserved == NO_MEMORY and needed > capacity)


def count_passing(capacity: Memory, reserved: Memory, line: Sequence[Memory]) -> int:
    if not line or not can_take_memory(capacity, reserved, line[0]):
        return 0
    return 1 + count_passing(capacity, reserved + line[0], line[1:])


def count_borrowed(needed: Memory, lent: Memory) -> Memory:
    return min(needed, max(lent, NO_MEMORY))


def count_pod_memory(limits: Iterable[Memory | None]) -> Memory | None:
    held = [limit for limit in limits if limit is not None]
    return sum(held, NO_MEMORY) if held else None


def find_passing(capacity: Memory, reserved: Memory, line: Sequence[MemoryNeed]) -> tuple[int, ...]:
    return _find_passing_from(capacity, reserved, line, MEMORY_RANKS)


def _find_passing_from(
    capacity: Memory, reserved: Memory, line: Sequence[MemoryNeed], ranks: Sequence[MemoryRank]
) -> tuple[int, ...]:
    if not ranks:
        return ()
    ranked = _find_ranked(line, ranks[0])
    passing = ranked[: count_passing(capacity, reserved, [line[at].limit for at in ranked])]
    if len(passing) < len(ranked):
        return passing
    taken = sum((line[at].limit for at in ranked), reserved)
    return (*ranked, *_find_passing_from(capacity, taken, line, ranks[1:]))


def _find_ranked(line: Sequence[MemoryNeed], rank: MemoryRank) -> tuple[int, ...]:
    return tuple(at for at, need in enumerate(line) if need.rank == rank)


def is_passing_at_once(
    capacity: Memory, reserved: Memory, line: Sequence[MemoryNeed], need: MemoryNeed, held: Memory
) -> bool:
    if held > NO_MEMORY or need.limit == NO_MEMORY:
        return True
    return len(line) in find_passing(capacity, reserved, [*line, need])
