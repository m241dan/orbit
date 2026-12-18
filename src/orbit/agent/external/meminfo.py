"""Reading the memory available from Linux's ``/proc/meminfo``, and the memory a runner can give
containers from its cgroups' ``memory.max`` or ``/proc/meminfo``."""

from pathlib import Path

from orbit.agent.domain.memory import Memory, parse_available_memory
from orbit.agent.domain.runner_memory import (
    find_cgroup_path,
    find_tightest_limit,
    list_cgroup_ancestors,
    parse_mem_total,
)

MEMINFO = Path("/proc/meminfo")
"""Where Linux says how its memory is used."""

ROOT = Path("/")
"""The root Linux's ``/proc`` and ``/sys`` are found under."""


def read_available_memory(path: Path = MEMINFO) -> Memory | None:
    """The memory available, as the ``MemAvailable`` line of ``path`` says; none where
    there's no such file or line, as off Linux, or it can't be read."""
    text = _read(path)
    return None if text is None else parse_available_memory(text)


def read_memory_capacity(root: Path = ROOT) -> Memory | None:
    """The memory, in whole MB, this process can give containers: the tightest limit the
    ``memory.max`` of its own cgroup v2, or of any cgroup above it, sets, under ``root``, else
    the machine's ``MemTotal``; none where neither can be read, as off Linux."""
    limit = _read_cgroup_limit(root)
    if limit is not None:
        return limit
    meminfo = _read(root / "proc" / "meminfo")
    return None if meminfo is None else parse_mem_total(meminfo)


def _read_cgroup_limit(root: Path) -> Memory | None:
    """The tightest limit, in whole MB, of this process's cgroup v2 under ``root`` and the cgroups
    above it; none where none sets one, or none can be read."""
    cgroup = _read(root / "proc" / "self" / "cgroup")
    path = None if cgroup is None else find_cgroup_path(cgroup)
    if path is None:
        return None
    memory_maxes = (
        _read(root / "sys" / "fs" / "cgroup" / ancestor.lstrip("/") / "memory.max")
        for ancestor in list_cgroup_ancestors(path)
    )
    return find_tightest_limit(text for text in memory_maxes if text is not None)


def _read(path: Path) -> str | None:
    """The text of ``path``; none where it can't be read."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
