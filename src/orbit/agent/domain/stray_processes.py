"""Stray processes: whether an agent left a process running beyond those it had at its first
``get_task``, each process told by its pid and start time."""

from dataclasses import dataclass
from typing import Literal, TypeIs


@dataclass(frozen=True)
class ProcessIdentity:
    """A live process: its ``pid``, and the clock ticks since boot it started at, ``start_ticks``,
    which tell it from a later process given the same pid."""

    pid: int
    start_ticks: int


@dataclass(frozen=True)
class Unscanned:
    """A scan of the processes that couldn't be made: there's no scanner, or it failed."""


UNSCANNED = Unscanned()
"""The one scan that couldn't be made."""

ProcessScan = frozenset[ProcessIdentity] | Unscanned
"""The live processes a scan found, or :data:`UNSCANNED` when it couldn't be made."""

ProcessCheck = Literal["clear", "strays", "unknown"]
"""Whether the agent left a process running beyond those it had at its first ``get_task``:
``"clear"`` when it didn't, ``"strays"`` when it did, and ``"unknown"`` when it can't be told."""


def check_processes(baseline: ProcessScan, now: ProcessScan) -> ProcessCheck:
    """Whether the agent's processes ``now`` hold any beyond its ``baseline``: unknown when
    either is :data:`UNSCANNED`."""
    match baseline, now:
        case frozenset(), frozenset():
            return "clear" if now <= baseline else "strays"
        case _:
            return "unknown"


def is_scanned(scan: ProcessScan) -> TypeIs[frozenset[ProcessIdentity]]:
    """Whether ``scan`` was made, so its processes are known."""
    return not isinstance(scan, Unscanned)
