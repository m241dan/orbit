import re
from collections.abc import Iterable

from orbit.agent.domain.memory import NO_MEMORY, Memory, convert_kibibytes, convert_megabytes

_CGROUP_V2 = re.compile(r"^0::(/.*)$", re.MULTILINE)

_LIMIT = re.compile(r"^\s*(\d{1,20})\s*$")

_TOTAL = re.compile(r"^MemTotal:\s+(\d{1,20})\s+kB\s*$", re.MULTILINE)


def find_cgroup_path(cgroup: str) -> str | None:
    found = _CGROUP_V2.search(cgroup)
    return None if found is None else found.group(1)


def list_cgroup_ancestors(path: str) -> tuple[str, ...]:
    parts = [part for part in path.split("/") if part]
    return tuple("/" + "/".join(parts[:depth]) for depth in range(len(parts), -1, -1))


def find_tightest_limit(memory_maxes: Iterable[str]) -> Memory | None:
    limits = (parse_memory_max(memory_max) for memory_max in memory_maxes)
    return min((limit for limit in limits if limit is not None), default=None)


def parse_memory_max(memory_max: str) -> Memory | None:
    found = _LIMIT.match(memory_max)
    return _trim_to_megabytes(NO_MEMORY if found is None else Memory(bytes=int(found.group(1))))


def parse_mem_total(meminfo: str) -> Memory | None:
    found = _TOTAL.search(meminfo)
    return _trim_to_megabytes(
        NO_MEMORY if found is None else convert_kibibytes(int(found.group(1)))
    )


def _trim_to_megabytes(memory: Memory) -> Memory | None:
    return convert_megabytes(memory.megabytes) if memory.megabytes > 0 else None
