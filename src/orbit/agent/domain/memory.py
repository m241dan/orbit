from collections.abc import Iterable, Sequence
from dataclasses import dataclass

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
class MemoryWait:
    task_id: str | None
    free: Memory
    needed: Memory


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


def is_passing_at_once(
    capacity: Memory, reserved: Memory, line: Sequence[Memory], needed: Memory, held: Memory
) -> bool:
    if held > NO_MEMORY or needed == NO_MEMORY:
        return True
    return count_passing(capacity, reserved, [*line, needed]) > len(line)
