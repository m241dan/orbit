from pathlib import Path

from orbit.agent.domain.memory import Memory, parse_available_memory
from orbit.agent.domain.runner_memory import (
    find_cgroup_path,
    find_tightest_limit,
    list_cgroup_ancestors,
    parse_mem_total,
)

MEMINFO = Path("/proc/meminfo")

ROOT = Path("/")


def read_available_memory(path: Path = MEMINFO) -> Memory | None:
    text = _read(path)
    return None if text is None else parse_available_memory(text)


def read_memory_capacity(root: Path = ROOT) -> Memory | None:
    limit = _read_cgroup_limit(root)
    if limit is not None:
        return limit
    meminfo = _read(root / "proc" / "meminfo")
    return None if meminfo is None else parse_mem_total(meminfo)


def _read_cgroup_limit(root: Path) -> Memory | None:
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
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
