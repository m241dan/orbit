from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import accumulate, repeat, takewhile
from typing import Literal, TypeIs

from orbit.wording import ELLIPSIS, join_capped, keep_head


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    start_ticks: int
    command: str = field(default="", compare=False)
    parent_pid: int | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Unscanned:
    pass


UNSCANNED = Unscanned()

ProcessScan = frozenset[ProcessIdentity] | Unscanned

_NO_PARENT = ProcessIdentity(pid=0, start_ticks=0)

MAX_LISTED_STRAYS = 5

MAX_STRAY_COMMAND_CHARACTERS = 80


def find_strays(
    baseline: ProcessScan, now: ProcessScan, own: frozenset[ProcessIdentity]
) -> frozenset[ProcessIdentity] | Unscanned:
    """The processes in ``now`` beyond ``baseline``, but those of ``own``, the processes Orbit
    started for the turn, and every process whose parent chain within ``now`` reaches one."""
    match baseline, now:
        case frozenset(), frozenset():
            by_pid = {process.pid: process for process in now}
            return frozenset(
                process for process in now - baseline if not _is_under(process, own, by_pid)
            )
        case _:
            return UNSCANNED


def _is_under(
    process: ProcessIdentity,
    own: frozenset[ProcessIdentity],
    by_pid: Mapping[int, ProcessIdentity],
) -> bool:
    def find_parent(current: ProcessIdentity, _: None) -> ProcessIdentity:
        if current.parent_pid is None:
            return _NO_PARENT
        return by_pid.get(current.parent_pid, _NO_PARENT)

    chain = accumulate(repeat(None, len(by_pid)), find_parent, initial=process)
    return any(each in own for each in takewhile(lambda each: each is not _NO_PARENT, chain))


def word_stray(stray: ProcessIdentity) -> str:
    if not stray.command:
        return f"pid {stray.pid}"
    return keep_head(stray.command, MAX_STRAY_COMMAND_CHARACTERS, ELLIPSIS)


def word_strays(strays: Iterable[ProcessIdentity]) -> str:
    ordered = sorted(strays, key=lambda stray: (stray.command, stray.pid, stray.start_ticks))
    return join_capped([word_stray(stray) for stray in ordered], MAX_LISTED_STRAYS)


def is_scanned(scan: ProcessScan) -> TypeIs[frozenset[ProcessIdentity]]:
    return not isinstance(scan, Unscanned)


BaselineCall = Literal["get_task", "orbit", "foreign"]

BaselineMove = Literal["scan", "refuse"]


def find_baseline_move(call: BaselineCall) -> BaselineMove:
    return "refuse" if call == "foreign" else "scan"


OwnStart = Literal["awaited", "reported"]

StartedCall = Literal["orbit", "foreign"]

StartMove = Literal["keep", "report", "refuse"]


def find_start_move(
    call: StartedCall, own_start: OwnStart, baseline: ProcessScan | None
) -> StartMove:
    if call == "orbit":
        return "report" if own_start == "awaited" else "keep"
    if baseline is None:
        return "refuse"
    return "refuse" if own_start == "awaited" else "keep"


def find_opening_tool(opened_with: str | None, tool: str) -> str:
    return tool if opened_with is None else opened_with
