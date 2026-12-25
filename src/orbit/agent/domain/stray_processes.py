from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal, TypeIs

from orbit.wording import keep_head


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    start_ticks: int
    command: str = field(default="", compare=False)


@dataclass(frozen=True)
class Unscanned:
    pass


UNSCANNED = Unscanned()

ProcessScan = frozenset[ProcessIdentity] | Unscanned

MAX_LISTED_STRAYS = 5

MAX_STRAY_COMMAND_LENGTH = 80

STRAY_COMMAND_CUT = "…"


def find_strays(baseline: ProcessScan, now: ProcessScan) -> frozenset[ProcessIdentity] | Unscanned:
    match baseline, now:
        case frozenset(), frozenset():
            return now - baseline
        case _:
            return UNSCANNED


def word_stray(stray: ProcessIdentity) -> str:
    if not stray.command:
        return f"pid {stray.pid}"
    return keep_head(stray.command, MAX_STRAY_COMMAND_LENGTH, STRAY_COMMAND_CUT)


def word_strays(strays: Iterable[ProcessIdentity]) -> str:
    ordered = sorted(strays, key=lambda stray: (stray.command, stray.pid, stray.start_ticks))
    listed = ", ".join(word_stray(stray) for stray in ordered[:MAX_LISTED_STRAYS])
    unlisted = len(ordered) - MAX_LISTED_STRAYS
    return f"{listed}, and {unlisted} more" if unlisted > 0 else listed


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
