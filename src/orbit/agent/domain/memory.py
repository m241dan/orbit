import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from orbit.wording import GIGABYTE

MEMORY_RECHECK = timedelta(seconds=5)

_BYTES_PER_MEGABYTE = 1024 * 1024

_BYTES_PER_KIBIBYTE = 1024

SHOWN_MEMORY = GIGABYTE // 10

_AVAILABLE = re.compile(r"^MemAvailable:\s+(\d{1,20})\s+kB\s*$", re.MULTILINE)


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


def parse_available_memory(meminfo: str) -> Memory | None:
    found = _AVAILABLE.search(meminfo)
    return None if found is None else convert_kibibytes(int(found.group(1)))


def convert_gigabytes(gigabytes: float | None) -> Memory | None:
    return None if gigabytes is None else Memory(bytes=int(gigabytes * GIGABYTE))


def convert_to_shown_memory(free: Memory) -> Memory:
    return Memory(bytes=round(free.bytes * 10 / GIGABYTE) * SHOWN_MEMORY)


def is_short_of_memory(free: Memory | None, needed: Memory | None) -> bool:
    return free is not None and needed is not None and free < needed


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


def is_passing_at_once(
    capacity: Memory, reserved: Memory, line: Sequence[Memory], needed: Memory, lent: Memory
) -> bool:
    rest = needed - count_borrowed(needed, lent)
    return rest == NO_MEMORY or count_passing(capacity, reserved, [*line, rest]) > len(line)
