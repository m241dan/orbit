"""What the planner's auto depth does as a planner turn ends: which of the drafts it proposed
orbit accepts, whether a turn a usage limit or an outage cut off carries on, and what it says of
them."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from orbit.agent.domain.usage_limits import RuntimeStop, runtime_name, word_time
from orbit.protocol import PLANNER, QUEUED_UNTIL_OWNED, Disposition, PlannerDepth, TurnEndReason

AutoStart = Literal["started", "joined", "paused", "queued"]
"""What became of the run as drafts were accepted: it ``started``, they ``joined`` the run going,
they wait for the work lane's pause to end (``paused``), or the run is ``queued`` until this orbit
owns the repository."""


@dataclass(frozen=True)
class StartRefused:
    """The run wasn't started, as ``RunTasks`` was refused with ``message``."""

    message: str


@dataclass(frozen=True)
class EndedTurn:
    """A conversational turn that ended: the ``role`` that took it, the ``reason`` it ended, and
    the ids of the drafts it ``proposed``, in order; one that ended in error at its runtime's
    usage limit or with its API not answering has that ``stop``, with the ``error`` it reported.
    The ``runtime`` it ran on, if known.
    """

    role: str
    reason: TurnEndReason
    proposed: tuple[str, ...]
    stop: RuntimeStop | None = None
    error: str = ""
    runtime: str | None = None


@dataclass(frozen=True)
class AcceptDrafts:
    """Accept the drafts ``task_ids``, in order, and start the run."""

    task_ids: tuple[str, ...]


@dataclass(frozen=True)
class CarryOn:
    """Wait out ``stop``, which cut the turn off, then have the planner carry on, remembering the
    drafts ``task_ids`` to accept once a turn completes."""

    stop: RuntimeStop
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

AutoDecision = AcceptDrafts | CarryOn | LeaveDrafts
"""What orbit does with a turn's drafts as it ends."""

CARRYING_ON_NOTE = "The planner is carrying on now."
"""Said as the planner carries on a turn a usage limit or an outage cut off."""

CARRY_ON_CANCELLED_NOTE = "The planner won't carry on by itself."
"""Said when the user stops the planner waiting to carry on a turn that was cut off."""

CARRY_ON_DROPPED_NOTE = "The planner won't carry on after all: a turn of its ended first."
"""Said when a planner turn ends while the turn carrying on, already said to be carrying on,
waits in the planner's line, so that turn is dropped."""


def decide_drafts(
    turn: EndedTurn, depth: PlannerDepth, drafts: Collection[str], carried: tuple[str, ...] = ()
) -> AutoDecision:
    """What to do with the drafts ``turn`` proposed, and the ``carried`` ones the cut-off turns
    it carries on proposed, that are still among ``drafts``, the ids of the drafts on the
    board, with the planner at ``depth`` as it ended: at ``auto``, a planner turn a usage limit
    or an outage cut off carries on, remembering them, one that completed accepts them, and one
    that didn't leaves them, saying why; any other role, depth, or a turn whose drafts all went,
    leaves them silently."""
    left = _filter_drafts((*carried, *turn.proposed), drafts)
    if not _is_auto(turn, depth):
        return LeaveDrafts()
    if turn.reason == "error" and turn.stop is not None:
        return CarryOn(turn.stop, left)
    if not left:
        return LeaveDrafts()
    if turn.reason == "completed":
        return AcceptDrafts(left)
    return LeaveDrafts(word_unaccepted(turn.reason, len(left)))


def _filter_drafts(task_ids: tuple[str, ...], drafts: Collection[str]) -> tuple[str, ...]:
    """The ids among ``task_ids`` that are still among ``drafts``, in order, each once."""
    return tuple(dict.fromkeys(task_id for task_id in task_ids if task_id in drafts))


def _is_auto(turn: EndedTurn, depth: PlannerDepth) -> bool:
    """Whether ``turn`` is the planner's at the ``auto`` depth, ``depth``."""
    return turn.role == PLANNER and depth == "auto"


def find_answering_runtime(turn: EndedTurn) -> str | None:
    """The runtime whose API answered ``turn``, which forgets its outage: the one it ran on, if
    known and the turn completed; none otherwise, as a turn that failed may not have heard from
    its API."""
    return turn.runtime if turn.reason == "completed" else None


def word_unaccepted(reason: TurnEndReason, count: int) -> str:
    """The notice that the planner's turn, ended for ``reason``, left its ``count`` drafts
    unaccepted."""
    drafts = "draft wasn't" if count == 1 else f"{count} drafts weren't"
    return f"The planner's turn ended ({reason}), so its {drafts} accepted."


def decide_start(running: bool, paused: bool) -> AutoStart | None:
    """What becomes of the run as drafts are accepted without starting it: they join it if it's
    ``running``, even if the lane is also ``paused``, or wait for the pause to end; ``None``
    means the run is to be started."""
    if running:
        return "joined"
    return "paused" if paused else None


def decide_started(disposition: Disposition) -> AutoStart:
    """What became of the run ``RunTasks`` was answered with ``disposition`` for: ``queued``
    until this orbit owns the repository, or ``started``."""
    return "queued" if disposition == QUEUED_UNTIL_OWNED else "started"


def word_accepted(count: int, start: AutoStart | StartRefused, refusal: str | None = None) -> str:
    """The notice that ``count`` drafts were accepted, and what became of the run as ``start``
    says, with the ``refusal`` that stopped the rest being accepted, if one did."""
    tasks, they, s = ("1 task", "it", "s") if count == 1 else (f"{count} tasks", "they", "")
    said = (
        f"{tasks}, but the run didn't start: {start.message}"
        if isinstance(start, StartRefused)
        else _AFTER_ACCEPTING[start].format(tasks=tasks, they=they, s=s)
    )
    rest = "" if refusal is None else f" The others weren't accepted: {refusal}"
    return f"Accepted {said}{rest}"


def word_waiting(stop: RuntimeStop, at: datetime) -> str:
    """The notice that the planner, cut off by ``stop``, carries on by itself ``at``."""
    name, when = runtime_name(stop.runtime), word_time(at)
    if stop.failure.kind == "usage_limit":
        return f"The planner hit {name}'s usage limit; it carries on by itself at {when}."
    return f"{name}'s API isn't answering; the planner carries on by itself at {when}."


def carry_on_note(stop: RuntimeStop) -> str:
    """What the planner hears as it carries on the turn ``stop`` cut off."""
    cause = "the usage limit" if stop.failure.kind == "usage_limit" else "an API outage"
    return f"Your last turn was cut off by {cause}; carry on from where you stopped."
