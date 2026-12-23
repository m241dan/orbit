from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Literal, assert_never

from orbit.headless.task_landing import (
    Holding,
    InPlace,
    Landing,
    Merged,
    Subject,
    Unlanded,
    Unsettled,
    Waiting,
    settle_landing,
    word_ending,
)
from orbit.protocol import (
    ACTIVE_STATUSES,
    OPEN_STATUSES,
    PLAN_TASK,
    PLANNER,
    AcceptTask,
    AgentStarted,
    AssistantMessage,
    Command,
    Event,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
    TaskMerged,
    TaskState,
    TurnFinished,
    extract_title,
)
from orbit.wording import counted, strip_controls

Bundling = Literal["none", "beside", "convert"]

PLANNING = "Planning the docs bundle…"

BESIDE = "Bootstrap this project's docs bundle; build it beside the existing docs."
CONVERT = "Bootstrap this project's docs bundle; convert the existing docs into it."

NO_DRAFTS = "The planner proposed no bundle tasks: {message}"

UNFINISHED_PLAN = "The planner's turn ended ({reason}) before it finished planning the bundle."

TASK_REMOVED = "A bundle task was taken off the task list."

_ASKS: Mapping[Bundling, str] = {"beside": BESIDE, "convert": CONVERT}


@dataclass(frozen=True)
class Planning:
    before: frozenset[str]
    agent: str | None = None
    last: str = ""


@dataclass(frozen=True)
class Running:
    tasks: tuple[str, ...]
    finished: frozenset[str] = frozenset()
    merges: Mapping[str, TaskMerged] = field(default_factory=dict)
    held: frozenset[str] = frozenset()


type Bootstrap = Planning | Running


@dataclass(frozen=True)
class Board:
    tasks: Mapping[str, TaskState]
    waiting: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Bootstrapped:
    pass


@dataclass(frozen=True)
class BundleFailed:
    message: str


type BundleEnd = Bootstrapped | BundleFailed


@dataclass(frozen=True)
class BundleNext:
    bootstrap: Bootstrap
    commands: tuple[Command, ...] = ()
    lines: tuple[str, ...] = ()
    end: BundleEnd | None = None


type _Settled = Literal["done", "unsettled"] | BundleFailed


def start_bootstrap(bundling: Bundling, board: Board, planner: str | None) -> BundleNext:
    before = frozenset(task.id for task in board.tasks.values() if task.status == "draft")
    commands = (
        SetPlannerDepth(depth="autonomous"),
        SendMessage(agent=PLANNER, text=_ASKS.get(bundling, BESIDE)),
    )
    return BundleNext(Planning(before, planner), commands, (PLANNING,))


def take_bundle_event(bootstrap: Bootstrap, event: Event, board: Board) -> BundleNext:
    if isinstance(bootstrap, Planning):
        return _take_planning(bootstrap, event, board)
    if isinstance(event, TaskMerged) and event.task_id in bootstrap.tasks:
        merges = {**bootstrap.merges, event.task_id: event}
        return follow_bundle(replace(bootstrap, merges=merges), board)
    return BundleNext(bootstrap)


def _take_planning(planning: Planning, event: Event, board: Board) -> BundleNext:
    match event:
        case AgentStarted():
            return BundleNext(_note_planner(planning, event))
        case AssistantMessage() | TurnFinished() if _is_planner(planning, event.agent_id):
            return _hear_planner(planning, event, board)
        case _:
            return BundleNext(planning)


def _note_planner(planning: Planning, started: AgentStarted) -> Planning:
    is_planner = (started.role, started.task_id) == (PLANNER, PLAN_TASK)
    return replace(planning, agent=started.agent_id) if is_planner else planning


def _is_planner(planning: Planning, agent: str | None) -> bool:
    return agent is not None and agent == planning.agent


def _hear_planner(
    planning: Planning, event: AssistantMessage | TurnFinished, board: Board
) -> BundleNext:
    if isinstance(event, AssistantMessage):
        return BundleNext(replace(planning, last=event.text))
    if event.reason != "completed":
        return BundleNext(planning, end=BundleFailed(UNFINISHED_PLAN.format(reason=event.reason)))
    return _run_drafts(planning, board)


def _run_drafts(planning: Planning, board: Board) -> BundleNext:
    drafts = tuple(task.id for task in board.tasks.values() if _is_new_draft(planning, task))
    if not drafts:
        return BundleNext(planning, end=BundleFailed(NO_DRAFTS.format(message=planning.last)))
    accepts = tuple(AcceptTask(task_id=draft) for draft in drafts)
    return BundleNext(Running(drafts), (*accepts, RunTasks()), (_word_running(len(drafts)),))


def _is_new_draft(planning: Planning, task: TaskState) -> bool:
    is_planners = task.status == "draft" and task.proposed_by == PLANNER
    return is_planners and task.id not in planning.before


def _word_running(count: int) -> str:
    return f"Running {counted(count, 'bundle task')}…"


def follow_bundle(bootstrap: Bootstrap, board: Board) -> BundleNext:
    if isinstance(bootstrap, Planning):
        return BundleNext(bootstrap)
    held = bootstrap.held | (board.waiting & frozenset(bootstrap.tasks))
    running = replace(bootstrap, held=held)
    settled = {
        task_id: _settle(running, board, task_id)
        for task_id in running.tasks
        if task_id not in running.finished
    }
    return _say_settled(running, board, settled)


def _say_settled(running: Running, board: Board, settled: Mapping[str, _Settled]) -> BundleNext:
    done = tuple(task_id for task_id, end in settled.items() if end == "done")
    lines = tuple(f"Done: {_title(board.tasks[task_id])}" for task_id in done)
    finished = replace(running, finished=running.finished | frozenset(done))
    return BundleNext(finished, lines=lines, end=_end_bundle(finished, settled.values()))


def _end_bundle(running: Running, settled: Iterable[_Settled]) -> BundleEnd | None:
    failure = next((end for end in settled if isinstance(end, BundleFailed)), None)
    if failure is not None:
        return failure
    return Bootstrapped() if len(running.finished) == len(running.tasks) else None


def _settle(running: Running, board: Board, task_id: str) -> _Settled:
    task = board.tasks.get(task_id)
    if task is None:
        return BundleFailed(TASK_REMOVED)
    if task.status in OPEN_STATUSES:
        return "unsettled"
    if task.status != "completed":
        return BundleFailed(_word_failure(task))
    return _settle_landing(running, board, task)


def _settle_landing(running: Running, board: Board, task: TaskState) -> _Settled:
    landing = _land(running, board, task.id)
    match landing:
        case Merged() | InPlace():
            return "done"
        case Unsettled():
            return "unsettled"
        case Unlanded(merge=merge):
            return BundleFailed(_word_unlanded(task, merge))
        case _:
            assert_never(landing)


def _land(running: Running, board: Board, task_id: str) -> Landing:
    waiting: Waiting = "waiting" if task_id in board.waiting else "not_waiting"
    held: Holding = "held" if task_id in running.held else "unheld"
    return settle_landing(running.merges.get(task_id), waiting, held)


def _word_failure(task: TaskState) -> str:
    return word_ending(task, Subject(_name(task)))


def _word_unlanded(task: TaskState, merge: TaskMerged | None) -> str:
    if merge is None:
        return f"{_name(task)} stopped waiting on the merge hold without landing."
    return f"{_name(task)} didn't land: {merge.detail or merge.result}"


def _name(task: TaskState) -> str:
    return f'The bundle task "{_title(task)}"'


def _title(task: TaskState) -> str:
    return strip_controls(extract_title(task.task.prompt) or task.id)


def find_bundle_agent(
    bootstrap: Bootstrap, tasks: Iterable[TaskState], agents: Mapping[str, str]
) -> str | None:
    if isinstance(bootstrap, Planning):
        return bootstrap.agent
    working = (agents.get(task.id) for task in tasks if _is_working(bootstrap, task))
    return next((agent for agent in working if agent is not None), None)


def _is_working(running: Running, task: TaskState) -> bool:
    return task.id in running.tasks and task.status in ACTIVE_STATUSES
