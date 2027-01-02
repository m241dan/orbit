from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from orbit.agent.domain.agent_errors import clean_agent_error
from orbit.agent.domain.scenario_judging import is_fixing, is_judging
from orbit.agent.domain.scenario_runs import find_blocking_need
from orbit.agent.domain.scenario_writing import is_background_task, is_repairing
from orbit.agent.domain.scenarios import (
    MAX_WRITE_ATTEMPTS,
    UNWRITTEN_SCENARIO,
    StoredScenario,
    is_retired,
)
from orbit.agent.domain.tool_arguments import read_text
from orbit.agent.domain.usage_limits import RuntimeStop, word_time
from orbit.protocol import (
    APPROVED_SCENARIO,
    FAILING_SCENARIO,
    PASSING_SCENARIO,
    PLANNER,
    QUEUED_UNTIL_OWNED,
    UNSETTLED_STATUSES,
    Disposition,
    PlannerDepth,
    TaskState,
    TurnEndReason,
    extract_title,
)
from orbit.protocol.scenarios import STUCK_RUNS, name_scenario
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


FinishOutcome = Literal["done", "refused"]


@dataclass(frozen=True)
class FinishAnswer:
    """The reply to ``finish_goal``, its ``message``, and whether the goal is marked done or the
    call refused, its ``outcome``."""

    message: str
    outcome: FinishOutcome


FINISHED_GOAL = FinishAnswer(FINISH_GOAL_REPLY, "done")


def find_goal_scenarios(
    scenarios: Sequence[StoredScenario], delivered: Collection[str]
) -> tuple[StoredScenario, ...]:
    return tuple(
        stored
        for stored in scenarios
        if stored.scenario.approval == APPROVED_SCENARIO
        and not is_retired(stored)
        and any(need in delivered for need in stored.scenario.needs)
    )


def decide_finish_goal(
    delivered: Collection[str], scenarios: Sequence[StoredScenario], tasks: Sequence[TaskState]
) -> FinishAnswer:
    """The answer to ``finish_goal`` for the goal that ``delivered`` these tasks: refused while
    one of its approved ``scenarios`` covers one of them that ended without landing, among
    ``tasks``, and naming those that don't pass yet, which hold the goal open."""
    held = find_goal_scenarios(scenarios, delivered)
    refusal = _refuse_unlanded(held, list_tasks_by_id(tasks))
    if refusal is not None:
        return FinishAnswer(refusal, "refused")
    waiting = _find_unpassed(held)
    if not waiting:
        return FINISHED_GOAL
    names = ", ".join(_name_scenario(stored) for stored in waiting)
    return FinishAnswer(
        f"{FINISH_GOAL_REPLY} Orbit keeps it open until these approved scenarios pass: {names}.",
        "done",
    )


def _refuse_unlanded(held: Sequence[StoredScenario], tasks: Mapping[str, TaskState]) -> str | None:
    found = next(
        (
            (stored.id, need)
            for stored in held
            if (need := find_blocking_need(stored, tasks)) is not None
        ),
        None,
    )
    if found is None:
        return None
    scenario_id, task_id = found
    return (
        f"{name_scenario(scenario_id)} {word_unlanded(task_id)}; deal with that task before"
        " finishing the goal."
    )


def _find_unpassed(held: Sequence[StoredScenario]) -> tuple[StoredScenario, ...]:
    return tuple(stored for stored in held if stored.scenario.status != PASSING_SCENARIO)


def _name_scenario(stored: StoredScenario) -> str:
    return f"{name_scenario(stored.id)} ({stored.scenario.title})"


WAITS_FOR_ANSWER = "waits for your answer"

NEVER_WRITTEN = "was never written"

UNWRITABLE = f"couldn't be written in {MAX_WRITE_ATTEMPTS} tries"


def word_unlanded(task_id: str) -> str:
    return f"covers task {task_id}, which didn't land"


def word_unrecorded(count: int) -> str:
    return f"gave no result in its last {count} runs"


def list_tasks_by_id(tasks: Sequence[TaskState]) -> Mapping[str, TaskState]:
    return {task.id: task for task in tasks}


def find_stuck_scenarios(
    goal_scenarios: Sequence[StoredScenario], tasks: Sequence[TaskState], fix_cap: int
) -> tuple[tuple[int, str], ...]:
    """Each of ``goal_scenarios``, none of which a run is going or due for, that can't get a
    result, by id, with the reason: one needs a task of ``tasks`` that ended without landing,
    waits for the owner's answer, still fails after ``fix_cap`` fixes, couldn't be written in
    :data:`MAX_WRITE_ATTEMPTS` tries, was never written, or gave no result in its last
    :data:`STUCK_RUNS` runs or more, with none of ``tasks`` going for it."""
    by_id = list_tasks_by_id(tasks)
    found = (
        (stored.id, _find_stuck_reason(stored, tasks, fix_cap, by_id)) for stored in goal_scenarios
    )
    return tuple((scenario_id, reason) for scenario_id, reason in found if reason is not None)


def _find_stuck_reason(
    stored: StoredScenario,
    tasks: Sequence[TaskState],
    fix_cap: int,
    by_id: Mapping[str, TaskState],
) -> str | None:
    scenario = stored.scenario
    missing = find_blocking_need(stored, by_id)
    if missing is not None:
        return word_unlanded(missing)
    if scenario.question is not None:
        return WAITS_FOR_ANSWER
    if _is_out_of_fixes(stored, tasks, fix_cap):
        return f"still fails after {counted(scenario.fix_attempts, 'fix', 'fixes')}"
    if _is_out_of_writes(stored, tasks):
        return UNWRITABLE
    return _find_unstarted_reason(stored, tasks)


def _find_unstarted_reason(stored: StoredScenario, tasks: Sequence[TaskState]) -> str | None:
    if _is_never_written(stored, tasks):
        return NEVER_WRITTEN
    unrecorded = stored.scenario.unrecorded
    if unrecorded is None or unrecorded.count < STUCK_RUNS or _is_pursued(stored, tasks):
        return None
    return word_unrecorded(unrecorded.count)


def _is_pursued(stored: StoredScenario, tasks: Sequence[TaskState]) -> bool:
    return any(
        _is_writing(task)
        or is_repairing(task, stored.id)
        or is_judging(task, stored.id)
        or is_fixing(task, stored.id)
        for task in tasks
    )


def _is_out_of_fixes(stored: StoredScenario, tasks: Sequence[TaskState], fix_cap: int) -> bool:
    scenario = stored.scenario
    capped = scenario.status == FAILING_SCENARIO and scenario.fix_attempts >= fix_cap
    return capped and not any(
        is_judging(task, stored.id) or is_fixing(task, stored.id) for task in tasks
    )


def _is_out_of_writes(stored: StoredScenario, tasks: Sequence[TaskState]) -> bool:
    scenario = stored.scenario
    capped = scenario.status != PASSING_SCENARIO and scenario.write_attempts >= MAX_WRITE_ATTEMPTS
    return capped and not any(is_repairing(task, stored.id) for task in tasks)


def _is_never_written(stored: StoredScenario, tasks: Sequence[TaskState]) -> bool:
    unwritten = stored.scenario.writing == UNWRITTEN_SCENARIO
    return unwritten and not any(_is_writing(task) for task in tasks)


def _is_writing(task: TaskState) -> bool:
    return is_background_task(task) and task.status in UNSETTLED_STATUSES


def word_stuck(goal_scenarios: Sequence[StoredScenario], stuck: Sequence[tuple[int, str]]) -> str:
    named = {stored.id: _name_scenario(stored) for stored in goal_scenarios}
    return "; ".join(f"{named[scenario_id]} {reason}" for scenario_id, reason in stuck)


@dataclass(frozen=True)
class ScenarioFacts:
    """What an idle session decides from beside its board: what holds a goal marked done open,
    the session's ``scenarios``, the fixes each may take, ``fix_cap``, and the ids of those a run
    is going or due for, ``running``, which aren't stuck while it is; and the ids of the tasks
    whose work waits to merge, ``waiting``, completed on the board but not landed, which a
    phase's wake-up lists apart."""

    scenarios: tuple[StoredScenario, ...]
    fix_cap: int
    running: frozenset[int] = frozenset()
    waiting: frozenset[str] = frozenset()


NO_SCENARIOS = ScenarioFacts((), 0)


MAX_PHASES = 10

StopOutcome = Literal[
    "phase_cap", "nothing_landed", "planned_nothing", "scenarios_stuck", "planner_failed"
]

LONGEST_PLANNER_FAILURE = 500

UNSAID_PLANNER_FAILURE = "it gave no error"

PlannerTurn = Literal["prompted", "wake_up"]

GoalHold = Literal["live", "until_run", "until_message", "ended"]

ReopenedHold = Literal["until_run", "ended"]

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
    delivered: tuple[str, ...] = ()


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
    """Auto stopped as ``outcome`` says after ``phases``, leaving ``goal``; ``stuck`` words the
    approved scenarios that can't pass, when they stopped it, and ``reason`` the planner turn's
    error, when it failed."""

    outcome: StopOutcome
    phases: int
    goal: Goal
    stuck: str = ""
    reason: str | None = None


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
    delivered = tuple(dict.fromkeys((*goal.delivered, *task_ids)))
    hold = "live" if task_ids else goal.hold
    return replace(goal, armed=armed, delivered=delivered, hold=hold)


def hold_goal(goal: Goal) -> Goal:
    return replace(goal, hold=find_reopened_hold(goal.hold), turn="prompted")


def find_reopened_hold(hold: GoalHold) -> ReopenedHold:
    return "ended" if hold == "ended" else "until_run"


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
    return run_goal(replace(goal, summary=done, hold=_lift_ended(goal.hold)))


def hear_message(goal: Goal) -> Goal:
    if goal.summary is not None:
        return Goal()
    hold = "live" if goal.hold == "until_message" else _lift_ended(goal.hold)
    return replace(goal, in_a_row=0, turn="prompted", hold=hold)


def _lift_ended(hold: GoalHold) -> GoalHold:
    return "live" if hold == "ended" else hold


ENDED_GOAL = Goal(hold="ended")


def stop_auto(
    outcome: StopOutcome, goal: Goal, phases: int, stuck: str = "", reason: str | None = None
) -> StopAuto:
    """Auto's stop as ``outcome`` says after ``phases``, keeping the tasks ``goal`` delivered for
    the goal a message carries on."""
    kept = replace(ENDED_GOAL, finished=phases, delivered=goal.delivered)
    return StopAuto(outcome, phases, kept, stuck, reason)


def end_turn(
    goal: Goal, turn: EndedTurn, decision: AutoDecision, awaiting_reply: bool = False
) -> Goal | StopAuto:
    """``goal`` once ``turn`` ended as ``decision`` says, or auto's stop; a turn that failed
    without a usage limit or an outage stops auto while the goal is live and not marked done, and
    a wake-up turn that planned nothing while ``awaiting_reply`` leaves the turn hearing the reply
    to be judged."""
    if _is_failing(goal, turn):
        return stop_auto(
            "planner_failed", goal, count_phases(goal), reason=word_planner_failure(turn.error)
        )
    if isinstance(decision, CarryOn) or goal.turn != "wake_up":
        return goal
    if _is_planning_nothing(goal, turn, decision):
        return goal if awaiting_reply else stop_auto("planned_nothing", goal, goal.finished)
    return replace(goal, turn="prompted")


def _is_failing(goal: Goal, turn: EndedTurn) -> bool:
    is_error = turn.reason == "error" and turn.stop is None
    return is_error and goal.summary is None and goal.hold != "ended"


def word_planner_failure(error: str) -> str:
    """The planner turn's untrusted ``error`` as :class:`StopAuto`'s reason: cleaned of bearer
    tokens and known secrets, one line, cut to :data:`LONGEST_PLANNER_FAILURE` characters."""
    cleaned = clean_agent_error(error, {}, LONGEST_PLANNER_FAILURE)
    return cleaned or UNSAID_PLANNER_FAILURE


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
    held: ScenarioFacts = NO_SCENARIOS,
) -> IdleDecision | None:
    """What to do as the session is idle with ``tasks`` on the board; none while a task other
    than a scenario writer's waits, while the ``carried`` turns carry on, while the goal's
    wake-up is held or has nothing armed and the goal isn't done, or while the goal is done but
    the approved scenarios of ``held`` it delivered for don't all pass, none of them stuck."""
    if is_carrying_on(carried, turn_pending) or not _is_due(goal, tasks):
        return None
    phases = count_phases(goal)
    if goal.summary is not None:
        return _decide_end(goal, EndGoal(phases, goal.summary), tasks, held)
    return _decide_phase(goal, phases, _find_armed(goal, tasks), held.waiting)


def _decide_end(
    goal: Goal, end: EndGoal, tasks: Sequence[TaskState], held: ScenarioFacts
) -> EndGoal | StopAuto | None:
    waiting = _find_unpassed(find_goal_scenarios(held.scenarios, goal.delivered))
    if not waiting:
        return end
    unrun = [stored for stored in waiting if stored.id not in held.running]
    stuck = find_stuck_scenarios(unrun, tasks, held.fix_cap)
    if not stuck:
        return None
    return stop_auto("scenarios_stuck", goal, end.phases, word_stuck(unrun, stuck))


def _find_armed(goal: Goal, tasks: Sequence[TaskState]) -> list[TaskState]:
    armed = set(goal.armed)
    return [task for task in tasks if task.id in armed]


def _decide_phase(
    goal: Goal, phases: int, phase: Sequence[TaskState], waiting: Collection[str]
) -> Wake | StopAuto:
    in_a_row = goal.in_a_row + 1
    if _is_landing_nothing(phase):
        return stop_auto("nothing_landed", goal, phases)
    if in_a_row >= MAX_PHASES:
        return stop_auto("phase_cap", goal, phases)
    woken = Goal(phases, in_a_row, turn="wake_up", delivered=goal.delivered)
    return Wake(word_phase(phases, phase, waiting), woken)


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
    "scenarios_stuck": (
        "Auto stopped: approved scenarios can't pass: {stuck}. Send a message to carry on."
    ),
    "planner_failed": (
        "Auto stopped: the planner's turn failed ({reason}). Send a message to carry on."
    ),
}


def word_stopped(
    outcome: StopOutcome, phases: int, stuck: str = "", reason: str | None = None
) -> str:
    return _STOPPED[outcome].format(cap=MAX_PHASES, phases=phases, stuck=stuck, reason=reason)


def word_phase(number: int, tasks: Sequence[TaskState], waiting: Collection[str]) -> str:
    """The wake-up note for phase ``number`` of ``tasks``: a completed task whose id is in
    ``waiting`` is listed as waiting to merge, not as landed."""
    named = [(_label_phase_task(task, waiting), _name_phase_task(task)) for task in tasks]
    parts = tuple(
        (label, [name for each, name in named if each == label]) for label in _PHASE_LABELS
    )
    return " ".join((f"Phase {number} has finished.", *_word_parts(parts), _CHECK_GOAL))


_PHASE_LABELS = ("Landed", "Waiting to merge", "Failed")


def _label_phase_task(task: TaskState, waiting: Collection[str]) -> str:
    if task.status != "completed":
        return "Failed"
    return "Waiting to merge" if task.id in waiting else "Landed"


def _name_phase_task(task: TaskState) -> str:
    return extract_title(task.task.prompt) if task.status == "completed" else _word_failed(task)


def word_waiting_work(tasks: Sequence[TaskState]) -> str:
    listed = "; ".join(f"task {task.id}, {extract_title(task.task.prompt)}" for task in tasks)
    return (
        "Your checkout holds work waiting to merge, completed on the board but not landed yet:"
        f" {listed}."
    )


_CHECK_GOAL = (
    "Check the goal against its definition of done: plan the next phase, or call finish_goal if"
    " it's done."
)


def _word_parts(parts: Sequence[tuple[str, Sequence[str]]]) -> tuple[str, ...]:
    return tuple(f"{label}: {'; '.join(items)}." for label, items in parts if items)


def _word_failed(task: TaskState) -> str:
    return f"{extract_title(task.task.prompt)} ({task.reason or task.status})"


def word_done(phases: int, summary: str) -> str:
    said = f"Auto: the goal is done after {counted(phases, 'phase')}."
    return f"{said} {summary}" if summary else said
