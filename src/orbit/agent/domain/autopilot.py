"""What the planner's auto depth does as a planner turn ends: which of the drafts it proposed
orbit accepts, and what it says of them."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Literal

from orbit.protocol import PLANNER, PlannerDepth, TurnEndReason

AutoStart = Literal["started", "joined", "paused", "queued"]
"""What became of the run as drafts were accepted: it ``started``, they ``joined`` the run going,
they wait for the work lane's pause to end (``paused``), or the run is ``queued`` until this orbit
owns the repository."""


@dataclass(frozen=True)
class EndedTurn:
    """A conversational turn that ended: the ``role`` that took it, the ``reason`` it ended, and
    the ids of the drafts it ``proposed``, in order."""

    role: str
    reason: TurnEndReason
    proposed: tuple[str, ...]


@dataclass(frozen=True)
class AcceptDrafts:
    """Accept the drafts ``task_ids``, in order, and start the run."""

    task_ids: tuple[str, ...]


@dataclass(frozen=True)
class LeaveDrafts:
    """Leave the drafts as they are, saying ``notice`` if there's one."""

    notice: str | None = None


_AFTER_ACCEPTING: Mapping[AutoStart, str] = {
    "started": "{tasks} and started the run.",
    "joined": "{tasks}; {they} join{s} the run going.",
    "paused": "{tasks}; {they} run{s} when the pause ends.",
    "queued": "{tasks}; {they} run{s} once this orbit owns the repository.",
}
"""What's said after "Accepted" for each thing that became of the run, of ``tasks`` accepted,
called ``they``, the verbs taking ``s``."""

AutoDecision = AcceptDrafts | LeaveDrafts
"""What orbit does with a turn's drafts as it ends."""


def decide_drafts(turn: EndedTurn, depth: PlannerDepth, drafts: Collection[str]) -> AutoDecision:
    """What to do with the drafts ``turn`` proposed that are still among ``drafts``, the ids of
    the drafts on the board, with the planner at ``depth`` as it ended: at ``auto``, a planner
    turn that completed accepts them, and one that didn't leaves them, saying why; any other
    role, depth, or a turn whose drafts all went, leaves them silently."""
    left = tuple(task_id for task_id in turn.proposed if task_id in drafts)
    if not _is_auto(turn, depth) or not left:
        return LeaveDrafts()
    if turn.reason == "completed":
        return AcceptDrafts(left)
    return LeaveDrafts(word_unaccepted(turn.reason, len(left)))


def _is_auto(turn: EndedTurn, depth: PlannerDepth) -> bool:
    """Whether ``turn`` is the planner's at the ``auto`` depth, ``depth``."""
    return turn.role == PLANNER and depth == "auto"


def word_unaccepted(reason: TurnEndReason, count: int) -> str:
    """The notice that the planner's turn, ended for ``reason``, left its ``count`` drafts
    unaccepted."""
    drafts = "draft wasn't" if count == 1 else f"{count} drafts weren't"
    return f"The planner's turn ended ({reason}), so its {drafts} accepted."


def word_accepted(count: int, start: AutoStart) -> str:
    """The notice that ``count`` drafts were accepted, and what became of the run as ``start``
    says."""
    tasks, they, s = ("1 task", "it", "s") if count == 1 else (f"{count} tasks", "they", "")
    return f"Accepted {_AFTER_ACCEPTING[start].format(tasks=tasks, they=they, s=s)}"
