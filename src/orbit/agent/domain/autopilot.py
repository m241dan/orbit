from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from orbit.agent.domain.scenario_writing import is_background_task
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
from orbit.wording import counted, noun

AutoStart = Literal["started", "joined", "paused", "queued"]
LaneStart = Literal["joined", "paused", "to_start"]


@dataclass(frozen=True)
class StartRefused:
    message: str


@dataclass(frozen=True)
class EndedTurn:
    role: str
    reason: TurnEndReason
    proposed: tuple[str, ...]
    stop: RuntimeStop | None = None
    error: str = ""
    runtime: str | None = None
    done: str | None = None


@dataclass(frozen=True)
class AcceptDrafts:
    task_ids: tuple[str, ...]


@dataclass(frozen=True)
class CarryOn:
    stop: RuntimeStop
    task_ids: tuple[str, ...]


@dataclass(frozen=True)
class LeaveDrafts:
    notice: str | None = None


_AFTER_ACCEPTING: Mapping[AutoStart, str] = {
    "started": "{tasks} and started the run.",
    "joined": "{tasks}; {they} join{s} the run going.",
    "paused": "{tasks}; {they} run{s} when the pause ends.",
    "queued": "{tasks}; {they} run{s} once this orbit owns the repository.",
}

AutoDecision = AcceptDrafts | CarryOn | LeaveDrafts

CARRYING_ON_NOTE = "The planner is carrying on now."

CARRY_ON_CANCELLED_NOTE = "The planner won't carry on by itself."

CARRY_ON_DROPPED_NOTE = "The planner won't carry on after all: a turn of its ended first."


def decide_drafts(
    turn: EndedTurn, depth: PlannerDepth, drafts: Collection[str], carried: tuple[str, ...] = ()
) -> AutoDecision:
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
    return tuple(dict.fromkeys(task_id for task_id in task_ids if task_id in drafts))


def _is_auto(turn: EndedTurn, depth: PlannerDepth) -> bool:
    return turn.role == PLANNER and depth == "auto"


def find_answering_runtime(turn: EndedTurn) -> str | None:
    """The runtime whose API answered ``turn``, which forgets its outage; none unless the turn
    completed, as a turn that failed may not have heard from its API."""
    return turn.runtime if turn.reason == "completed" else None


def word_unaccepted(reason: TurnEndReason, count: int) -> str:
    drafts = f"{noun(count, 'draft', f'{count} drafts')} {noun(count, "wasn't", "weren't")}"
    return f"The planner's turn ended ({reason}), so its {drafts} accepted."


def decide_start(running: bool, paused: bool) -> LaneStart:
    if running:
        return "joined"
    return "paused" if paused else "to_start"


def decide_started(disposition: Disposition) -> AutoStart:
    return "queued" if disposition == QUEUED_UNTIL_OWNED else "started"


def word_accepted(count: int, start: AutoStart | StartRefused, refusal: str | None = None) -> str:
    tasks = counted(count, "task")
    they, s = noun(count, "it", "they"), noun(count, "s", "")
    said = (
        f"{tasks}, but the run didn't start: {start.message}"
        if isinstance(start, StartRefused)
        else _AFTER_ACCEPTING[start].format(tasks=tasks, they=they, s=s)
    )
    rest = "" if refusal is None else f" The others weren't accepted: {refusal}"
    return f"Accepted {said}{rest}"


def word_waiting(stop: RuntimeStop, at: datetime) -> str:
    name, when = stop.name, word_time(at)
    if stop.failure.kind == "usage_limit":
        return f"The planner hit {name}'s usage limit; it carries on by itself at {when}."
    return f"{name}'s API isn't answering; the planner carries on by itself at {when}."


def carry_on_note(stop: RuntimeStop) -> str:
    cause = "the usage limit" if stop.failure.kind == "usage_limit" else "an API outage"
    return f"Your last turn was cut off by {cause}; carry on from where you stopped."


FINISH_GOAL_REPLY = "Marked the goal done."

FINISH_GOAL_REFUSAL = "finish_goal works only for the planner at the auto depth."


def refuse_finish_goal(role: str, depth: PlannerDepth) -> str | None:
    return None if role == PLANNER and depth == "auto" else FINISH_GOAL_REFUSAL


def read_goal_summary(arguments: Mapping[str, Any]) -> str:
    return read_text(arguments, "summary")


MAX_PHASES = 10

StopOutcome = Literal["phase_cap", "nothing_landed", "planned_nothing"]

PlannerTurn = Literal["prompted", "wake_up"]

GoalHold = Literal["live", "until_run", "until_message"]

CarryOnStage = Literal["none", "waiting"]


@dataclass(frozen=True)
class CarriedTurns:
    """The planner turns a usage limit or an outage cut off, carried on: ``drafts`` and
    ``summary`` go together, each rule keeping both or dropping both, and ``stage``."""

    drafts: tuple[str, ...] = ()
    summary: str | None = None
    stage: CarryOnStage = "none"


NO_CARRIED = CarriedTurns()


def settle_carried(carried: CarriedTurns, turn: EndedTurn, decision: AutoDecision) -> CarriedTurns:
    if not isinstance(decision, CarryOn):
        return NO_CARRIED
    summary = carried.summary if turn.done is None else turn.done
    return replace(carried, drafts=decision.task_ids, summary=summary)


def wait_carried(carried: CarriedTurns) -> CarriedTurns:
    return replace(carried, stage="waiting")


def cancel_carried(carried: CarriedTurns) -> CarriedTurns:
    """``carried`` once nothing waits to carry it on, its drafts and summary kept for the next
    planner turn that completes, even if the turn carrying them on is dropped."""
    return replace(carried, stage="none")


def drop_carried(carried: CarriedTurns) -> CarriedTurns:
    return NO_CARRIED


def is_carrying_on(carried: CarriedTurns, turn_pending: bool) -> bool:
    return carried.stage == "waiting" or turn_pending


@dataclass(frozen=True)
class Goal:
    finished: int = 0
    in_a_row: int = 0
    armed: tuple[str, ...] = ()
    summary: str | None = None
    turn: PlannerTurn = "prompted"
    hold: GoalHold = "live"


@dataclass(frozen=True)
class Wake:
    note: str
    goal: Goal


@dataclass(frozen=True)
class EndGoal:
    phases: int
    summary: str


@dataclass(frozen=True)
class StopAuto:
    outcome: StopOutcome
    phases: int
    goal: Goal


IdleDecision = Wake | EndGoal | StopAuto


@dataclass(frozen=True)
class AutoState:
    goal: Goal = Goal()
    carried: CarriedTurns = NO_CARRIED


NO_AUTO = AutoState()


def reopen_auto(state: AutoState) -> AutoState:
    return AutoState(hold_goal(state.goal), cancel_carried(state.carried))


def arm_goal(goal: Goal, task_ids: Sequence[str]) -> Goal:
    if goal.hold == "until_message":
        return goal
    armed = tuple(dict.fromkeys((*goal.armed, *task_ids)))
    return replace(goal, armed=armed, hold="live" if task_ids else goal.hold)


def hold_goal(goal: Goal) -> Goal:
    return replace(goal, hold="until_run", turn="prompted")


def run_goal(goal: Goal) -> Goal:
    return replace(goal, hold="live") if goal.hold == "until_run" else goal


def disarm_goal(goal: Goal) -> Goal:
    return replace(goal, armed=())


def stop_goal(goal: Goal) -> Goal:
    return replace(goal, armed=(), hold="until_message")


def mark_done(goal: Goal, turn: EndedTurn, decision: AutoDecision, carried: CarriedTurns) -> Goal:
    done = carried.summary if turn.done is None else turn.done
    if isinstance(decision, CarryOn) or turn.reason != "completed" or done is None:
        return goal
    return run_goal(replace(goal, summary=done))


def hear_message(goal: Goal) -> Goal:
    if goal.summary is not None:
        return Goal()
    hold = "live" if goal.hold == "until_message" else goal.hold
    return replace(goal, in_a_row=0, turn="prompted", hold=hold)


def stop_auto(outcome: StopOutcome, phases: int) -> StopAuto:
    return StopAuto(outcome, phases, Goal(finished=phases))


def end_turn(
    goal: Goal, turn: EndedTurn, decision: AutoDecision, awaiting_reply: bool = False
) -> Goal | StopAuto:
    """``goal`` once ``turn`` ended as ``decision`` says, or auto's stop; a wake-up turn that
    planned nothing while ``awaiting_reply`` leaves the turn hearing the reply to be judged."""
    if isinstance(decision, CarryOn) or goal.turn != "wake_up":
        return goal
    if _is_planning_nothing(goal, turn, decision):
        return goal if awaiting_reply else stop_auto("planned_nothing", goal.finished)
    return replace(goal, turn="prompted")


def _is_planning_nothing(goal: Goal, turn: EndedTurn, decision: AutoDecision) -> bool:
    has_drafts = isinstance(decision, AcceptDrafts)
    return turn.reason == "completed" and not has_drafts and goal.summary is None


def is_opening_phase(before: Goal, after: Goal) -> bool:
    return not before.armed and bool(after.armed)


def count_phases(goal: Goal) -> int:
    return goal.finished + 1 if goal.armed else goal.finished


def decide_idle(
    goal: Goal,
    tasks: Sequence[TaskState],
    carried: CarriedTurns = NO_CARRIED,
    turn_pending: bool = False,
) -> IdleDecision | None:
    """What to do as the session is idle with ``tasks`` on the board; none while a task other
    than a scenario writer's waits, while the ``carried`` turns carry on, or while the goal's
    wake-up is held or has nothing armed and the goal isn't done."""
    if is_carrying_on(carried, turn_pending) or not _is_due(goal, tasks):
        return None
    phases = count_phases(goal)
    if goal.summary is not None:
        return EndGoal(phases, goal.summary)
    return _decide_phase(goal, phases, _find_armed(goal, tasks))


def _find_armed(goal: Goal, tasks: Sequence[TaskState]) -> list[TaskState]:
    armed = set(goal.armed)
    return [task for task in tasks if task.id in armed]


def _decide_phase(goal: Goal, phases: int, phase: Sequence[TaskState]) -> Wake | StopAuto:
    in_a_row = goal.in_a_row + 1
    if _is_landing_nothing(phase):
        return stop_auto("nothing_landed", phases)
    if in_a_row >= MAX_PHASES:
        return stop_auto("phase_cap", phases)
    return Wake(word_phase(phases, phase), Goal(phases, in_a_row, turn="wake_up"))


def _is_landing_nothing(phase: Sequence[TaskState]) -> bool:
    return bool(phase) and not any(task.status == "completed" for task in phase)


def _is_due(goal: Goal, tasks: Sequence[TaskState]) -> bool:
    pending = bool(goal.armed) or goal.summary is not None
    live = pending and goal.hold == "live"
    return live and not any(map(_is_holding_phase, tasks))


def _is_holding_phase(task: TaskState) -> bool:
    return task.status in UNSETTLED_STATUSES and not is_background_task(task)


_STOPPED: Mapping[StopOutcome, str] = {
    "phase_cap": (
        "Auto stopped after {cap} phases without a message from you; send one to carry on."
    ),
    "nothing_landed": "Auto stopped: phase {phases} landed nothing; send a message to carry on.",
    "planned_nothing": (
        "Auto stopped: the planner planned nothing more without saying the goal is done."
    ),
}


def word_stopped(outcome: StopOutcome, phases: int) -> str:
    return _STOPPED[outcome].format(cap=MAX_PHASES, phases=phases)


def word_phase(number: int, tasks: Sequence[TaskState]) -> str:
    landed = [extract_title(task.task.prompt) for task in tasks if task.status == "completed"]
    failed = [_word_failed(task) for task in tasks if task.status != "completed"]
    return " ".join((f"Phase {number} has finished.", *_word_parts(landed, failed), _CHECK_GOAL))


_CHECK_GOAL = (
    "Check the goal against its definition of done: plan the next phase, or call finish_goal if"
    " it's done."
)


def _word_parts(landed: Sequence[str], failed: Sequence[str]) -> tuple[str, ...]:
    parts = (("Landed", landed), ("Failed", failed))
    return tuple(f"{label}: {'; '.join(items)}." for label, items in parts if items)


def _word_failed(task: TaskState) -> str:
    return f"{extract_title(task.task.prompt)} ({task.reason or task.status})"


def word_done(phases: int, summary: str) -> str:
    said = f"Auto: the goal is done after {counted(phases, 'phase')}."
    return f"{said} {summary}" if summary else said
