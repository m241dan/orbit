import os
from collections.abc import Callable, Collection

from orbit.agent.domain.machine import Bytes, Machine

type Affinity = Callable[[int], Collection[int]]

type CpuCount = Callable[[], int | None]

type Sysconf = Callable[[str], int]

SCHED_GETAFFINITY: Affinity | None = getattr(os, "sched_getaffinity", None)

SYSCONF: Sysconf | None = getattr(os, "sysconf", None)


def read_machine(
    affinity: Affinity | None = SCHED_GETAFFINITY,
    cpu_count: CpuCount = os.cpu_count,
    sysconf: Sysconf | None = SYSCONF,
) -> Machine:
    from_affinity = None if affinity is None else _positive(lambda: len(affinity(0)))
    cpus = from_affinity if from_affinity is not None else _positive(cpu_count)
    return Machine(cpus, None if sysconf is None else _read_memory(sysconf))


def _read_memory(sysconf: Sysconf) -> Bytes | None:
    pages = _positive(lambda: sysconf("SC_PHYS_PAGES"))
    page_size = _positive(lambda: sysconf("SC_PAGE_SIZE"))
    return None if pages is None or page_size is None else Bytes(pages * page_size)


def _positive(read: Callable[[], int | None]) -> int | None:
    try:
        value = read()
    except ValueError, OSError:
        return None
    return value if value is not None and value > 0 else None
