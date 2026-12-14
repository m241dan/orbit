"""Reading the memory available from Linux's ``/proc/meminfo``, and the memory a runner can give
containers from its cgroup's ``memory.max`` or ``/proc/meminfo``."""

from pathlib import Path

from orbit.agent.domain.memory import parse_available_memory
from orbit.agent.domain.runner_memory import find_cgroup_path, parse_mem_total, parse_memory_max

MEMINFO = Path("/proc/meminfo")
"""Where Linux says how its memory is used."""

ROOT = Path("/")
"""The root Linux's ``/proc`` and ``/sys`` are found under."""


def read_available_memory(path: Path = MEMINFO) -> int | None:
    """The bytes of memory available, as the ``MemAvailable`` line of ``path`` says; none where
    there's no such file or line, as off Linux, or it can't be read."""
    text = _read(path)
    return None if text is None else parse_available_memory(text)


def read_memory_capacity(root: Path = ROOT) -> int | None:
    """The memory, in MB, this process can give containers: its own cgroup v2's
    ``memory.max``, under ``root``, when it sets a limit, else the machine's ``MemTotal``; none
    where neither can be read, as off Linux."""
    limit = _read_cgroup_limit(root)
    if limit is not None:
        return limit
    meminfo = _read(root / "proc" / "meminfo")
    return None if meminfo is None else parse_mem_total(meminfo)


def _read_cgroup_limit(root: Path) -> int | None:
    """The limit, in MB, of this process's cgroup v2 under ``root``; none without one, or where
    it can't be read."""
    cgroup = _read(root / "proc" / "self" / "cgroup")
    path = None if cgroup is None else find_cgroup_path(cgroup)
    if path is None:
        return None
    memory_max = _read(root / "sys" / "fs" / "cgroup" / path.lstrip("/") / "memory.max")
    return None if memory_max is None else parse_memory_max(memory_max)


def _read(path: Path) -> str | None:
    """The text of ``path``; none where it can't be read."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
