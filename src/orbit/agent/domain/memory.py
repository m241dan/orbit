"""The gates on memory: what ``/proc/meminfo`` says is available, and whether a coder or a
check run waits for more before it starts; and, with habitats enabled, whether a container may
start while others' limits hold the runner's memory."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from orbit.wording import GIGABYTE

MEMORY_RECHECK = timedelta(seconds=5)
"""How long the runs waiting for memory wait before the free memory is read again."""

_BYTES_PER_MEGABYTE = 1024 * 1024
"""The bytes in a MB, as containers' memory limits and the runner's capacity count them."""

_BYTES_PER_KIBIBYTE = 1024
"""The bytes in a KiB, as ``/proc/meminfo`` counts them."""

SHOWN_MEMORY = GIGABYTE // 10
"""The bytes in the tenth of a GB free memory is shown to."""

_AVAILABLE = re.compile(r"^MemAvailable:\s+(\d{1,20})\s+kB\s*$", re.MULTILINE)
"""``/proc/meminfo``'s line of the memory available, in KiB."""


@dataclass(frozen=True, order=True)
class Memory:
    """An amount of memory, ``bytes`` of it, ordered by size; negative for an amount owed, as
    when what a task lends falls below nothing. :func:`convert_megabytes` and
    :func:`convert_kibibytes` make one from other units."""

    bytes: int

    @property
    def megabytes(self) -> int:
        """The whole MB in this memory, rounded down."""
        return self.bytes // _BYTES_PER_MEGABYTE

    def __add__(self, other: Memory) -> Memory:
        return Memory(bytes=self.bytes + other.bytes)

    def __sub__(self, other: Memory) -> Memory:
        return Memory(bytes=self.bytes - other.bytes)

    def __neg__(self) -> Memory:
        return Memory(bytes=-self.bytes)


NO_MEMORY = Memory(bytes=0)
"""No memory at all."""


def convert_kibibytes(kibibytes: int) -> Memory:
    """``kibibytes`` KiB of memory."""
    return Memory(bytes=kibibytes * _BYTES_PER_KIBIBYTE)


def convert_megabytes(megabytes: int) -> Memory:
    """``megabytes`` MB of memory."""
    return Memory(bytes=megabytes * _BYTES_PER_MEGABYTE)


def parse_available_memory(meminfo: str) -> Memory | None:
    """The memory available that ``meminfo``, the text of ``/proc/meminfo``, gives; none
    without its ``MemAvailable`` line."""
    found = _AVAILABLE.search(meminfo)
    return None if found is None else convert_kibibytes(int(found.group(1)))


def convert_gigabytes(gigabytes: float | None) -> Memory | None:
    """``gigabytes`` GB of memory, rounded down to the byte; none for none."""
    return None if gigabytes is None else Memory(bytes=int(gigabytes * GIGABYTE))


def convert_to_shown_memory(free: Memory) -> Memory:
    """``free`` rounded to the tenth of a GB it's shown to, so readings that differ by less
    than shows are the same."""
    return Memory(bytes=round(free.bytes * 10 / GIGABYTE) * SHOWN_MEMORY)


def is_short_of_memory(free: Memory | None, needed: Memory | None) -> bool:
    """Whether a run waits for memory while ``free`` is free and it ``needed`` that much: only
    while both are known and less is free than needed."""
    return free is not None and needed is not None and free < needed


@dataclass(frozen=True)
class MemoryWait:
    """A run waiting for memory, asked for by task ``task_id``, if a task asked for it, while
    ``free`` is free and it needs ``needed``."""

    task_id: str | None
    free: Memory
    needed: Memory


def can_take_memory(capacity: Memory, reserved: Memory, needed: Memory) -> bool:
    """Whether a container limited to ``needed`` may start while the containers started hold
    ``reserved`` of the runner's ``capacity``: while what's left is enough, or, for a limit
    above the whole capacity, while nothing is held, so it runs alone rather than never."""
    return capacity - reserved >= needed or (reserved == NO_MEMORY and needed > capacity)


def count_passing(capacity: Memory, reserved: Memory, line: Sequence[Memory]) -> int:
    """How many containers at the head of ``line``, the memory each limits one waiting to, in
    the order they came, may start now, first come, first served, while ``reserved`` of the
    runner's ``capacity`` is held: each as :func:`can_take_memory` says, holding its own, and
    none after one that may not."""
    if not line or not can_take_memory(capacity, reserved, line[0]):
        return 0
    return 1 + count_passing(capacity, reserved + line[0], line[1:])


def count_borrowed(needed: Memory, lent: Memory) -> Memory:
    """The memory of its ``needed`` a container borrows from the ``lent`` its asker's
    containers already hold and haven't lent on, as an agent's check run borrows its turn's:
    all it needs while they hold that much, else what they hold."""
    return min(needed, max(lent, NO_MEMORY))


def is_passing_at_once(
    capacity: Memory, reserved: Memory, line: Sequence[Memory], needed: Memory, lent: Memory
) -> bool:
    """Whether a container limited to ``needed``, asked for by one whose containers lend it
    ``lent``, may start now while ``reserved`` of the runner's ``capacity`` is held and
    ``line`` waits: at once, ahead of the line, when what it borrows covers its limit, as it
    holds nothing more, so a turn's own check never waits behind that turn's limit; else when
    the rest of its limit passes behind the line, as :func:`count_passing` says."""
    rest = needed - count_borrowed(needed, lent)
    return rest == NO_MEMORY or count_passing(capacity, reserved, [*line, rest]) > len(line)
