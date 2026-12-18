"""How much memory a runner can give containers, read from the files Linux describes it in: the
tightest ``memory.max`` of its own cgroup v2, named by ``/proc/self/cgroup``, and that cgroup's
ancestors, else ``MemTotal`` in ``/proc/meminfo``."""

import re
from collections.abc import Iterable

from orbit.agent.domain.memory import NO_MEMORY, Memory, convert_kibibytes, convert_megabytes

_CGROUP_V2 = re.compile(r"^0::(/.*)$", re.MULTILINE)
"""``/proc/self/cgroup``'s line of the cgroup v2 the process is in, and its path."""

_LIMIT = re.compile(r"^\s*(\d{1,20})\s*$")
"""A ``memory.max`` setting a limit, in bytes."""

_TOTAL = re.compile(r"^MemTotal:\s+(\d{1,20})\s+kB\s*$", re.MULTILINE)
"""``/proc/meminfo``'s line of the machine's memory, in KiB."""


def find_cgroup_path(cgroup: str) -> str | None:
    """The path of the cgroup v2 that ``cgroup``, the text of ``/proc/self/cgroup``, names in
    its ``0::`` line; none without one, as under cgroup v1 alone."""
    found = _CGROUP_V2.search(cgroup)
    return None if found is None else found.group(1)


def list_cgroup_ancestors(path: str) -> tuple[str, ...]:
    """The cgroup ``path`` and each cgroup above it, up to the root ``/``, leaf first: every
    one whose ``memory.max`` binds a process in ``path``."""
    parts = [part for part in path.split("/") if part]
    return tuple("/" + "/".join(parts[:depth]) for depth in range(len(parts), -1, -1))


def find_tightest_limit(memory_maxes: Iterable[str]) -> Memory | None:
    """The smallest limit that any of ``memory_maxes``, texts of cgroups' ``memory.max``, sets;
    none where none sets one, as when all say ``max``."""
    limits = (parse_memory_max(memory_max) for memory_max in memory_maxes)
    return min((limit for limit in limits if limit is not None), default=None)


def parse_memory_max(memory_max: str) -> Memory | None:
    """The limit, rounded down to a whole MB, that ``memory_max``, the text of a cgroup's
    ``memory.max``, sets; none for ``max``, no limit, or for less than a MB or anything else."""
    found = _LIMIT.match(memory_max)
    return _trim_to_megabytes(NO_MEMORY if found is None else Memory(bytes=int(found.group(1))))


def parse_mem_total(meminfo: str) -> Memory | None:
    """The machine's memory, rounded down to a whole MB, that ``meminfo``, the text of
    ``/proc/meminfo``, gives in its ``MemTotal`` line; none without one, or for less than a
    MB."""
    found = _TOTAL.search(meminfo)
    return _trim_to_megabytes(
        NO_MEMORY if found is None else convert_kibibytes(int(found.group(1)))
    )


def _trim_to_megabytes(memory: Memory) -> Memory | None:
    """``memory`` rounded down to a whole MB; none for less than a MB."""
    return convert_megabytes(memory.megabytes) if memory.megabytes > 0 else None
