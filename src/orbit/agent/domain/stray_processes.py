from dataclasses import dataclass, field
from typing import Literal, TypeIs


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

ProcessCheck = Literal["clear", "strays", "unknown"]


def check_processes(baseline: ProcessScan, now: ProcessScan) -> ProcessCheck:
    match baseline, now:
        case frozenset(), frozenset():
            return "clear" if now <= baseline else "strays"
        case _:
            return "unknown"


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
