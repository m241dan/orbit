from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class RunnerAccepted:
    pass


@dataclass(frozen=True)
class RunnerRefused:
    reason: str


RunnerCheck = RunnerAccepted | RunnerRefused


def refuse_first(reasons: Iterable[str]) -> RunnerCheck:
    reason = next(iter(reasons), None)
    return RunnerAccepted() if reason is None else RunnerRefused(reason)


REMOVAL_GONE = 1

REMOVAL_IN_USE = 2


class Removal(Enum):
    REMOVED = "removed"

    IN_USE = "in use"

    FAILED = "failed"


def read_removal(status: int, errors: str, gone_message: str) -> Removal:
    if status == 0:
        return Removal.REMOVED
    if status == REMOVAL_IN_USE:
        return Removal.IN_USE
    if status == REMOVAL_GONE and gone_message in errors:
        return Removal.REMOVED
    return Removal.FAILED
