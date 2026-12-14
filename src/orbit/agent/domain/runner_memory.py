"""How much memory a runner can give containers, read from the files Linux describes it in: its
own cgroup v2's ``memory.max``, named by ``/proc/self/cgroup``, else ``MemTotal`` in
``/proc/meminfo``."""

import re

_MB = 1024 * 1024
"""The bytes in a MB."""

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


def parse_memory_max(memory_max: str) -> int | None:
    """The limit, in MB, that ``memory_max``, the text of a cgroup's ``memory.max``, sets; none
    for ``max``, no limit, or for less than a MB or anything else."""
    found = _LIMIT.match(memory_max)
    megabytes = 0 if found is None else int(found.group(1)) // _MB
    return megabytes or None


def parse_mem_total(meminfo: str) -> int | None:
    """The machine's memory, in MB, that ``meminfo``, the text of ``/proc/meminfo``, gives in
    its ``MemTotal`` line; none without one, or for less than a MB."""
    found = _TOTAL.search(meminfo)
    megabytes = 0 if found is None else int(found.group(1)) // 1024
    return megabytes or None
