"""What the planner's auto depth does as a planner turn ends: which of the drafts it proposed
orbit accepts, whether a turn a usage limit or an outage cut off carries on, and what it says of
them; and as the session goes idle, whether a phase has finished, waking the planner, the goal
is done, or auto stops a runaway run."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from orbit.agent.domain.tool_arguments import read_text
from orbit.agent.domain.usage_limits import RuntimeStop, word_time
from orbit.protocol import (
    PLANNER,
    QUEUED_UNTIL_OWNED,
    UNSETTLED_STATUSES,
    Disposition,
    PlannerDepth,
    TaskState,
    TurnEndReason,
    extract_title,
)
from orbit.wording import counted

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
    The ``runtime`` it ran on, if known, and the summary it marked the goal ``done`` with, if it
    called ``finish_goal``.
    """

    role: str
    reason: TurnEndReason
    proposed: tuple[str, ...]
    stop: RuntimeStop | None = None
    error: str = ""
    runtime: str | None = None
    done: str | None = None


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
    tasks = counted(count, "task")
    they, s = ("it", "s") if count == 1 else ("they", "")
    said = (
        f"{tasks}, but the run didn't start: {start.message}"
        if isinstance(start, StartRefused)
        else _AFTER_ACCEPTING[start].format(tasks=tasks, they=they, s=s)
    )
    rest = "" if refusal is None else f" The others weren't accepted: {refusal}"
    return f"Accepted {said}{rest}"


def word_waiting(stop: RuntimeStop, at: datetime) -> str:
    """The notice that the planner, cut off by ``stop``, carries on by itself ``at``."""
    name, when = stop.name, word_time(at)
    if stop.failure.kind == "usage_limit":
        return f"The planner hit {name}'s usage limit; it carries on by itself at {when}."
    return f"{name}'s API isn't answering; the planner carries on by itself at {when}."


def carry_on_note(stop: RuntimeStop) -> str:
    """What the planner hears as it carries on the turn ``stop`` cut off."""
    cause = "the usage limit" if stop.failure.kind == "usage_limit" else "an API outage"
    return f"Your last turn was cut off by {cause}; carry on from where you stopped."


FINISH_GOAL_REPLY = "Marked the goal done."
"""What ``finish_goal`` answers the planner at the ``auto`` depth."""

FINISH_GOAL_REFUSAL = "finish_goal works only for the planner at the auto depth."
"""What ``finish_goal`` answers any other caller, or the planner at another depth."""


def refuse_finish_goal(role: str, depth: PlannerDepth) -> str | None:
    """Why ``role``, with the planner at ``depth``, can't mark the goal done; none for the
    planner at ``auto``."""
    return None if role == PLANNER and depth == "auto" else FINISH_GOAL_REFUSAL


def read_goal_summary(arguments: Mapping[str, Any]) -> str:
    """The summary of the goal the planner marks done with ``arguments``; empty when they give
    none."""
    return read_text(arguments, "summary")


PHASE_CAP = 10
"""How many phases in a row, with no message from the user, auto runs before it stops."""

StopOutcome = Literal["phase_cap", "nothing_landed", "planned_nothing"]
"""The ways auto stops a runaway run, as ``AutoEnded`` outcomes: the protocol's
``AUTO_PHASE_CAP``, ``AUTO_NOTHING_LANDED`` and ``AUTO_PLANNED_NOTHING``, which a test holds
them to."""

PlannerTurn = Literal["prompted", "wake_up"]
"""The planner turn the goal waits on: a ``wake_up`` turn, as a phase finished, or one
``prompted`` otherwise."""

GoalHold = Literal["live", "until_run", "until_message"]
"""Whether the goal's wake-up is ``live``, held ``until_run``, as the session it was saved with
was reopened or orbit is closing, until the session runs again, or held ``until_message``, as the
batch it runs in was stopped, until the planner hears a message, such as the batch's resume."""

CarryOnStage = Literal["none", "waiting"]
"""Where the wait to carry on a planner turn a usage limit or an outage cut off stands: its wait
for the reset or the backoff is ``waiting``, or there's ``none``, as it ended, handing the turn
carrying it on to the planner's line, or was cancelled. The planner's seat, not this, knows
whether that turn waits in its line or runs."""


@dataclass(frozen=True)
class CarriedTurns:
    """The planner turns a usage limit or an outage cut off, carried on: the ids of the
    ``drafts`` they proposed, to accept once a turn completes, the ``summary`` one marked the
    goal done with, if one did, held until a turn completes, and the ``stage`` their wait to
    carry on stands at. The drafts and the summary go together: each rule keeps both or drops
    both."""

    drafts: tuple[str, ...] = ()
    summary: str | None = None
    stage: CarryOnStage = "none"


NO_CARRIED = CarriedTurns()
"""No planner turn cut off and carried on."""


def settle_carried(carried: CarriedTurns, turn: EndedTurn, decision: AutoDecision) -> CarriedTurns:
    """``carried`` once the planner's ``turn`` ended, ``decision`` saying what became of its
    drafts: a turn cut off and carrying on remembers the drafts the decision carries and the
    summary it, or the turns it carried on, marked the goal done with, its stage as it was until
    its wait starts; any other turn took over from them, so nothing is carried."""
    if not isinstance(decision, CarryOn):
        return NO_CARRIED
    summary = carried.summary if turn.done is None else turn.done
    return replace(carried, drafts=decision.task_ids, summary=summary)


def wait_carried(carried: CarriedTurns) -> CarriedTurns:
    """``carried`` once its wait for the reset or the backoff started."""
    return replace(carried, stage="waiting")


def cancel_carried(carried: CarriedTurns) -> CarriedTurns:
    """``carried`` once nothing waits to carry it on any more, as its wait ended, handing the turn
    carrying it on to the planner's line, or was cancelled by a message to the planner or the
    user stopping the work: the drafts and the summary are still taken up by the next planner
    turn that completes, even if the turn carrying them on is dropped from the planner's line,
    as a halt does."""
    return replace(carried, stage="none")


def drop_carried(carried: CarriedTurns) -> CarriedTurns:
    """``carried`` once dropped, as the planner's conversation was reset, its depth left
    ``auto`` or the session was left: nothing carried on, neither drafts nor summary."""
    return NO_CARRIED


def is_carrying_on(carried: CarriedTurns, turn_pending: bool) -> bool:
    """Whether a carry-on of ``carried`` is pending: its wait hasn't ended, or a turn carrying
    it on waits in the planner's line or runs, as ``turn_pending`` says."""
    return carried.stage == "waiting" or turn_pending


@dataclass(frozen=True)
class Goal:
    """Where the auto depth's goal stands: how many phases ``finished`` with a wake-up, how many
    of them ``in_a_row`` since the user's last message or auto's last stop, the tasks auto
    accepted that the next wake-up waits for, ``armed``, in order, the ``summary`` the planner
    marked the goal done with, if it did, the planner ``turn`` it waits on, and whether its
    wake-up is ``hold``, held until the session runs again or the planner hears a message."""

    finished: int = 0
    in_a_row: int = 0
    armed: tuple[str, ...] = ()
    summary: str | None = None
    turn: PlannerTurn = "prompted"
    hold: GoalHold = "live"


@dataclass(frozen=True)
class Wake:
    """Wake the planner with ``note``, as a phase finished, the goal going on as ``goal``."""

    note: str
    goal: Goal


@dataclass(frozen=True)
class EndGoal:
    """Say the goal is done after ``phases`` phases, as the planner's ``summary`` says."""

    phases: int
    summary: str


@dataclass(frozen=True)
class StopAuto:
    """Stop auto after ``phases`` phases with ``outcome``, waking the planner no more, the goal
    going on as ``goal`` once the user carries on."""

    outcome: StopOutcome
    phases: int
    goal: Goal


IdleDecision = Wake | EndGoal | StopAuto
"""What orbit does as the session goes idle with a phase's tasks ended."""


@dataclass(frozen=True)
class AutoState:
    """The auto depth's state, as a session saves it: where its ``goal`` stands, and the
    ``carried`` cut-off planner turns."""

    goal: Goal = Goal()
    carried: CarriedTurns = NO_CARRIED


NO_AUTO = AutoState()
"""No goal, nor planner turn cut off and carried on."""


def reopen_auto(state: AutoState) -> AutoState:
    """``state`` as a session saved with it is reopened: the goal's wake-up held until the
    session runs again, and nothing carrying on the cut-off turns, as waits aren't saved."""
    return AutoState(hold_goal(state.goal), cancel_carried(state.carried))


def arm_goal(goal: Goal, task_ids: Sequence[str]) -> Goal:
    """``goal`` once auto accepted ``task_ids``, the next wake-up waiting for them too, and no
    longer held until the session runs again if any were accepted, as it runs again; a goal
    held until the planner hears a message arms nothing, as its batch was stopped."""
    if goal.hold == "until_message":
        return goal
    armed = tuple(dict.fromkeys((*goal.armed, *task_ids)))
    return replace(goal, armed=armed, hold="live" if task_ids else goal.hold)


def hold_goal(goal: Goal) -> Goal:
    """``goal`` as the session it was saved with is reopened, or orbit closes: its wake-up held
    until the session runs again, awaiting no wake-up turn, as none runs."""
    return replace(goal, hold="until_run", turn="prompted")


def run_goal(goal: Goal) -> Goal:
    """``goal`` once the session runs again: its wake-up no longer held until it does, still
    held until the planner hears a message if it was."""
    return replace(goal, hold="live") if goal.hold == "until_run" else goal


def disarm_goal(goal: Goal) -> Goal:
    """``goal`` once the user stopped the work: no wake-up armed, the phase count and summary
    carrying on."""
    return replace(goal, armed=())


def stop_goal(goal: Goal) -> Goal:
    """``goal`` once the batch it runs in was stopped: no wake-up armed, nor armed by the tasks
    auto accepts from then on, until the planner hears a message, the phase count and summary
    carrying on."""
    return replace(goal, armed=(), hold="until_message")


def mark_done(goal: Goal, turn: EndedTurn, decision: AutoDecision, carried: CarriedTurns) -> Goal:
    """``goal`` once ``turn`` ended, ``decision`` saying what became of its drafts: marked done
    with the summary it, or the ``carried`` turns it carried on, called ``finish_goal`` with, if
    it completed; left as it is while it's cut off and carrying on, as ``carried`` holds that
    summary, or if it ended otherwise, as only a turn that completed has its drafts accepted."""
    done = carried.summary if turn.done is None else turn.done
    if isinstance(decision, CarryOn) or turn.reason != "completed" or done is None:
        return goal
    return replace(goal, summary=done)


def hear_message(goal: Goal) -> Goal:
    """``goal`` once the user, or the batch it runs in, messaged the planner: a new goal if this
    one was marked done, or this one with no phases in a row and no wake-up turn awaited, as the
    message's turn runs first, no longer held until a message if it was."""
    if goal.summary is not None:
        return Goal()
    hold = "live" if goal.hold == "until_message" else goal.hold
    return replace(goal, in_a_row=0, turn="prompted", hold=hold)


def stop_auto(outcome: StopOutcome, phases: int) -> StopAuto:
    """Stop auto with ``outcome`` after ``phases`` phases, the phases counting on from there and
    afresh toward the cap."""
    return StopAuto(outcome, phases, Goal(finished=phases))


def end_turn(goal: Goal, turn: EndedTurn, decision: AutoDecision) -> Goal | StopAuto:
    """``goal`` once ``turn`` ended, ``decision`` saying what became of its drafts: a wake-up
    turn that completed with no drafts and without marking the goal done stops auto as it
    ``planned_nothing``; a turn cut off and carrying on leaves the goal waiting on it, and any
    other turn ends the wait."""
    if isinstance(decision, CarryOn) or goal.turn != "wake_up":
        return goal
    if _is_planning_nothing(goal, turn, decision):
        return stop_auto("planned_nothing", goal.finished)
    return replace(goal, turn="prompted")


def _is_planning_nothing(goal: Goal, turn: EndedTurn, decision: AutoDecision) -> bool:
    """Whether ``turn``, ``decision`` saying what became of its drafts, completed with none and
    without ``goal`` marked done."""
    has_drafts = isinstance(decision, AcceptDrafts)
    return turn.reason == "completed" and not has_drafts and goal.summary is None


def decide_idle(
    goal: Goal,
    tasks: Sequence[TaskState],
    carried: CarriedTurns = NO_CARRIED,
    turn_pending: bool = False,
) -> IdleDecision | None:
    """What to do as the session is idle with ``tasks`` on the board: once none waits, as every
    task ``goal`` armed has ended, say the goal is done if the planner marked it so, counting the
    phase its armed tasks make; stop auto if none of the phase's tasks landed, or at the phase
    cap; or wake the planner with the note on that phase. None while a task waits, while the
    ``carried`` cut-off planner turns are carrying on, as the turn carrying them on decides
    first, while the goal's wake-up is held until the session runs again, or with nothing armed
    and the goal not done."""
    if is_carrying_on(carried, turn_pending) or not _is_due(goal, tasks):
        return None
    phases = goal.finished + 1 if goal.armed else goal.finished
    if goal.summary is not None:
        return EndGoal(phases, goal.summary)
    return _decide_phase(goal, phases, _find_armed(goal, tasks))


def _find_armed(goal: Goal, tasks: Sequence[TaskState]) -> list[TaskState]:
    """The tasks among ``tasks`` that ``goal`` armed."""
    armed = set(goal.armed)
    return [task for task in tasks if task.id in armed]


def _decide_phase(goal: Goal, phases: int, phase: Sequence[TaskState]) -> Wake | StopAuto:
    """What to do as phase ``phases`` of ``goal`` finished with the tasks ``phase``: stop auto if
    none of them landed, or at the phase cap; or wake the planner with the note on it."""
    in_a_row = goal.in_a_row + 1
    if _is_landing_nothing(phase):
        return stop_auto("nothing_landed", phases)
    if in_a_row >= PHASE_CAP:
        return stop_auto("phase_cap", phases)
    return Wake(word_phase(phases, phase), Goal(phases, in_a_row, turn="wake_up"))


def _is_landing_nothing(phase: Sequence[TaskState]) -> bool:
    """Whether the phase's tasks, ``phase``, are some, and none of them landed."""
    return bool(phase) and not any(task.status == "completed" for task in phase)


def _is_due(goal: Goal, tasks: Sequence[TaskState]) -> bool:
    """Whether ``goal`` has something armed or is done, its wake-up not held, and none of
    ``tasks`` waits."""
    pending = bool(goal.armed) or goal.summary is not None
    live = pending and goal.hold == "live"
    return live and not any(task.status in UNSETTLED_STATUSES for task in tasks)


_STOPPED: Mapping[StopOutcome, str] = {
    "phase_cap": (
        "Auto stopped after {cap} phases without a message from you; send one to carry on."
    ),
    "nothing_landed": "Auto stopped: phase {phases} landed nothing; send a message to carry on.",
    "planned_nothing": (
        "Auto stopped: the planner planned nothing more without saying the goal is done."
    ),
}
"""The notice for each way auto stops, after ``phases`` phases, the phase cap being ``cap``."""


def word_stopped(outcome: StopOutcome, phases: int) -> str:
    """The notice that auto stopped with ``outcome`` after ``phases`` phases."""
    return _STOPPED[outcome].format(cap=PHASE_CAP, phases=phases)


def word_phase(number: int, tasks: Sequence[TaskState]) -> str:
    """The note waking the planner as phase ``number`` finished with ``tasks``: the titles of
    those that landed, and of those that failed with their reasons, each part left out when
    empty."""
    landed = [extract_title(task.task.prompt) for task in tasks if task.status == "completed"]
    failed = [_word_failed(task) for task in tasks if task.status != "completed"]
    return " ".join((f"Phase {number} has finished.", *_word_parts(landed, failed), _CHECK_GOAL))


_CHECK_GOAL = (
    "Check the goal against its definition of done: plan the next phase, or call finish_goal if"
    " it's done."
)
"""What the note waking the planner for a phase ends with."""


def _word_parts(landed: Sequence[str], failed: Sequence[str]) -> tuple[str, ...]:
    """The parts of the wake-up note listing the tasks ``landed`` and ``failed``, each left out
    when empty."""
    parts = (("Landed", landed), ("Failed", failed))
    return tuple(f"{label}: {'; '.join(items)}." for label, items in parts if items)


def _word_failed(task: TaskState) -> str:
    """The failed ``task``, named by its title, with its reason, or its status without one."""
    return f"{extract_title(task.task.prompt)} ({task.reason or task.status})"


def word_done(phases: int, summary: str) -> str:
    """The notice that the goal is done after ``phases`` phases, with the planner's
    ``summary``."""
    said = f"Auto: the goal is done after {counted(phases, 'phase')}."
    return f"{said} {summary}" if summary else said
