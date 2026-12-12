"""Stray processes: whether an agent left a process running beyond those it had at its first
``get_task``, each process told by its pid and start time."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ProcessIdentity:
    """A live process: its ``pid``, and the clock ticks since boot it started at, ``start_ticks``,
    which tell it from a later process given the same pid."""

    pid: int
    start_ticks: int


ProcessCheck = Literal["clear", "strays", "unknown"]
"""Whether the agent left a process running beyond those it had at its first ``get_task``:
``"clear"`` when it didn't, ``"strays"`` when it did, and ``"unknown"`` when it can't be told."""


def check_processes(
    baseline: frozenset[ProcessIdentity] | None, now: frozenset[ProcessIdentity] | None
) -> ProcessCheck:
    """Whether the agent's processes ``now`` hold any beyond its ``baseline``: unknown when
    either scan is ``None``, having failed."""
    if baseline is None or now is None:
        return "unknown"
    return "clear" if now <= baseline else "strays"
