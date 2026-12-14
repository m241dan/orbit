"""Stray processes: whether an agent left a process running beyond those it had at its baseline,
each process told by its pid and start time, and which of its calls takes that baseline."""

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


ScanMode = Literal["host", "turn"]
"""How a run's processes are scanned: ``"host"``, those carrying its agent's tag, on the host; or
``"turn"``, every process in the container of the turn it's in."""

BaselineCall = Literal["get_task", "orbit", "foreign"]
"""A call of the agent's as the baseline sees it: ``"get_task"``, any other of Orbit's tools
(``"orbit"``), or a tool that isn't Orbit's (``"foreign"``)."""

BaselineMove = Literal["scan", "refuse", "wait"]
"""What a call does to a baseline not yet taken: ``"scan"`` takes it, before the call is
answered; ``"refuse"`` takes it as :data:`UNSCANNED`, so nothing is reused; ``"wait"`` leaves it
for a later call."""


def find_baseline_move(mode: ScanMode, call: BaselineCall) -> BaselineMove:
    """What ``call`` does to the baseline of a run scanned in ``mode``, not yet taken. On the
    host, the agent's first ``get_task`` scans it, as by then its runtime and MCP servers are up,
    and nothing that could have started a stray comes before it. In a turn's container, the
    turn's first call of any kind takes it, so whatever the agent starts in the turn is a stray:
    an Orbit call scans it before it's answered, and a foreign call refuses it, since its tool may
    run before any scan lands."""
    match mode, call:
        case "host", "get_task":
            return "scan"
        case "host", _:
            return "wait"
        case "turn", "foreign":
            return "refuse"
        case _:
            return "scan"
