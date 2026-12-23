from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from orbit.protocol import TaskMerged, TaskState, TaskStatus

Waiting = Literal["waiting", "not_waiting"]

Holding = Literal["unheld", "held"]

_ENDINGS: Mapping[TaskStatus, str] = {
    "gave_up": "gave up",
    "unverified": "didn't pass verification",
    "error": "failed",
    "cancelled": "was stopped",
}


@dataclass(frozen=True)
class Merged:
    commit: str


@dataclass(frozen=True)
class InPlace:
    pass


@dataclass(frozen=True)
class Unsettled:
    pass


@dataclass(frozen=True)
class Unlanded:
    merge: TaskMerged | None = None


type Landing = Merged | InPlace | Unsettled | Unlanded


@dataclass(frozen=True)
class Subject:
    name: str
    overrides: Mapping[TaskStatus, str] = field(default_factory=dict)


def settle_landing(merge: TaskMerged | None, waiting: Waiting, held: Holding) -> Landing:
    if merge is not None:
        return Merged(merge.commit) if merge.result == "merged" else Unlanded(merge)
    if waiting == "waiting":
        return Unsettled()
    return Unlanded() if held == "held" else InPlace()


def word_ending(task: TaskState, subject: Subject) -> str:
    name = subject.overrides.get(task.status, subject.name)
    ending = f"{name} {_ENDINGS.get(task.status, 'ended')}"
    return f"{ending}: {task.reason}" if task.reason else f"{ending}."
