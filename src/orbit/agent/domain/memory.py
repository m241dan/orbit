"""The gate on free memory: what ``/proc/meminfo`` says is available, and whether a coder or a
check run waits for more before it starts."""

import re
from dataclasses import dataclass
from datetime import timedelta

from orbit.wording import GIGABYTE

MEMORY_RECHECK = timedelta(seconds=5)
"""How long the runs waiting for memory wait before the free memory is read again."""

SHOWN_MEMORY = GIGABYTE // 10
"""The bytes in the tenth of a GB free memory is shown to."""

_AVAILABLE = re.compile(r"^MemAvailable:\s+(\d{1,20})\s+kB\s*$", re.MULTILINE)
"""``/proc/meminfo``'s line of the memory available, in KiB."""


def parse_available_memory(meminfo: str) -> int | None:
    """The bytes of memory available that ``meminfo``, the text of ``/proc/meminfo``, gives;
    none without its ``MemAvailable`` line."""
    found = _AVAILABLE.search(meminfo)
    return None if found is None else int(found.group(1)) * 1024


def convert_to_bytes(gigabytes: float | None) -> int | None:
    """``gigabytes`` in bytes, rounded down; none for none."""
    return None if gigabytes is None else int(gigabytes * GIGABYTE)


def convert_to_shown_memory(free: int) -> int:
    """``free`` bytes rounded to the tenth of a GB they're shown to, so readings that differ by
    less than shows are the same."""
    return round(free * 10 / GIGABYTE) * SHOWN_MEMORY


def is_short_of_memory(free: int | None, needed: int | None) -> bool:
    """Whether a run waits for memory while ``free`` bytes are free and it ``needed`` that many:
    only while both are known and less is free than needed."""
    return free is not None and needed is not None and free < needed


@dataclass(frozen=True)
class MemoryWait:
    """A run waiting for memory, asked for by task ``task_id``, if a task asked for it, while
    ``free`` bytes are free and it needs ``needed``."""

    task_id: str | None
    free: int
    needed: int
