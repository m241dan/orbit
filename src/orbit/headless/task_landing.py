"""When a task ``orbit overview`` follows has settled: which statuses are still to run or running,
where a completed task's work stands as it merges, waits for a merge hold or is written in place,
and what says a task ended without its work done."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from orbit.protocol import ACTIVE_STATUSES, TaskMerged, TaskState, TaskStatus

UNFINISHED: frozenset[TaskStatus] = ACTIVE_STATUSES | frozenset[TaskStatus]({"pending"})
"""The statuses of a task still to run or running; a caller counting drafts adds ``draft``."""

Waiting = Literal["waiting", "not_waiting"]
"""Whether a completed task's work waits in the coder's tree for a merge hold to lift,
``waiting``, or doesn't, ``not_waiting``."""

Holding = Literal["unheld", "held"]
"""Whether a completed task's work was said to wait for a merge hold to lift, ``held``, or
wasn't, ``unheld``."""

_ENDINGS: Mapping[TaskStatus, str] = {
    "gave_up": "gave up",
    "unverified": "didn't pass verification",
    "error": "failed",
    "cancelled": "was stopped",
}
"""What says a task ended at each of these statuses without its work done."""


@dataclass(frozen=True)
class Merged:
    """The task's work merged onto the base branch as ``commit``."""

    commit: str


@dataclass(frozen=True)
class InPlace:
    """The task's work was written in place, without a merge or a merge hold to wait for."""


@dataclass(frozen=True)
class Unsettled:
    """The task's work waits for a merge hold to lift, not yet merged."""


@dataclass(frozen=True)
class Unlanded:
    """The task's work didn't land: ``merge`` says why it wasn't merged, or, when none, it
    stopped waiting on a merge hold without a merge."""

    merge: TaskMerged | None = None


type Landing = Merged | InPlace | Unsettled | Unlanded
"""Where a completed task's work stands: merged, written in place, unsettled, or unlanded."""


@dataclass(frozen=True)
class Subject:
    """Who a task's ending is said of: ``name`` at every status but those in ``overrides``, which
    name it their own way."""

    name: str
    overrides: Mapping[TaskStatus, str] = field(default_factory=dict)


def settle_landing(merge: TaskMerged | None, waiting: Waiting, held: Holding) -> Landing:
    """Where a completed task's work stands, as its ``merge`` says, if told, whether it is
    ``waiting`` for a merge hold to lift, and whether it was ``held``: merged, or unlanded with
    the merge when it wasn't; unsettled while it waits; unlanded once it stopped waiting without
    a merge; else written in place."""
    if merge is not None:
        return Merged(merge.commit) if merge.result == "merged" else Unlanded(merge)
    if waiting == "waiting":
        return Unsettled()
    return Unlanded() if held == "held" else InPlace()


def word_ending(task: TaskState, subject: Subject) -> str:
    """What says ``task`` ended without its work done, said of ``subject``, and why, if it
    says."""
    name = subject.overrides.get(task.status, subject.name)
    ending = f"{name} {_ENDINGS.get(task.status, 'ended')}"
    return f"{ending}: {task.reason}" if task.reason else f"{ending}."
