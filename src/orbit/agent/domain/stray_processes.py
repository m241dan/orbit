"""Stray processes: whether an agent left a process running beyond those it had at its baseline,
each process told by its pid and start time, which of its calls takes that baseline, and what the
starts its stream reports do to it."""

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


OwnStart = Literal["awaited", "reported"]
"""Whether the stream has reported the start of the call that takes a turn's baseline, the turn's
first call to Orbit's tools Orbit received, which pairs with the turn's first start of one of
Orbit's tools the stream reports: ``"awaited"`` until it has, ``"reported"`` once it has, and
always on the host, whose baseline waits for ``get_task``, before which no stray can start."""

StartedCall = Literal["orbit", "foreign"]
"""A call whose start the stream reported: to one of Orbit's tools (``"orbit"``), or to a tool
that isn't Orbit's (``"foreign"``)."""

StartMove = Literal["keep", "report", "refuse"]
"""What a reported start does to a baseline: ``"keep"`` leaves it; ``"report"`` marks its call's
own start reported, so the baseline can be trusted; ``"refuse"`` takes it as :data:`UNSCANNED`,
so nothing is reused."""


def find_start_move(
    mode: ScanMode, call: StartedCall, own_start: OwnStart, baseline: ProcessScan | None
) -> StartMove:
    """What the reported start of ``call`` does to the ``baseline`` of a run scanned in ``mode``
    (``None`` until its scan lands), whose call's own start is ``own_start``. The first start of
    one of Orbit's tools while that is awaited is its own. A foreign start before the baseline's
    call's own start refuses it, landed or not, as the stream and Orbit's tool calls arrive by
    separate channels, so its tool may have started processes before the scan; one before the
    scan lands refuses it where :func:`find_baseline_move` says so; and one after both is left to
    the stray check."""
    if call == "orbit":
        return "report" if own_start == "awaited" else "keep"
    if baseline is None:
        return "refuse" if find_baseline_move(mode, "foreign") == "refuse" else "keep"
    return "refuse" if own_start == "awaited" else "keep"
