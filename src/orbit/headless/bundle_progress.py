"""What ``orbit overview`` makes of bootstrapping the project's docs bundle before it writes the
overview: the planner's one turn at the ``autonomous`` depth, its drafts accepted and run as
ordinary tasks, the line it prints for each, and whether they all landed."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Literal

from orbit.protocol import (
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
    TaskStatus,
    TurnFinished,
)
from orbit.wording import strip_controls

Bundling = Literal["none", "beside", "convert"]
"""Whether ``orbit overview`` bootstraps the docs bundle before writing the overview: not at all,
``none``; building it beside the project's existing docs, ``beside``; or converting them into it,
``convert``."""

PLANNING = "Planning the docs bundle…"
"""What says the planner is planning the docs bundle."""

BESIDE = "Bootstrap this project's docs bundle; build it beside the existing docs."
CONVERT = "Bootstrap this project's docs bundle; convert the existing docs into it."
"""What ``orbit overview`` asks the planner, bootstrapping the bundle beside the existing docs or
converting them."""

NO_DRAFTS = "The planner proposed no bundle tasks: {message}"
"""Why ``orbit overview`` failed when the planner's turn ended with no drafts proposed, its last
message to fill in."""

UNFINISHED_PLAN = "The planner's turn ended ({reason}) before it finished planning the bundle."
"""Why ``orbit overview`` failed when the planner's turn ended uncompleted, such as on an error
or at its step limit, the reason it ended to fill in."""

HANDED_WITHOUT_BUNDLE = (
    "An orbit is running on this project; plan the docs bundle there, or run orbit overview"
    " --no-bundle."
)
"""Why ``orbit overview`` refused to hand the overview of a project without a docs bundle to the
orbit running here."""

CONVERT_WITHOUT_BUNDLE = (
    "--convert-docs converts the existing docs into a bundle; drop --no-bundle."
)
"""Why ``orbit overview --convert-docs --no-bundle`` is a usage error."""

TASK_REMOVED = "A bundle task was taken off the task list."
"""Why bootstrapping failed when one of the bundle tasks left the task list before it ended."""

_ASKS: Mapping[Bundling, str] = {"beside": BESIDE, "convert": CONVERT}
"""What ``orbit overview`` asks the planner for each way of bootstrapping."""

_UNFINISHED: frozenset[TaskStatus] = frozenset({"draft", "pending", "running", "verifying"})
"""The statuses of a bundle task still to run or running."""

_ENDINGS: Mapping[TaskStatus, str] = {
    "gave_up": "gave up",
    "unverified": "didn't pass verification",
    "error": "failed",
    "cancelled": "was stopped",
}
"""What says a bundle task ended at each of these statuses without its work done."""


@dataclass(frozen=True)
class Planning:
    """The planner's bootstrap turn under way: the ids of the drafts on the list ``before`` it,
    the planner's ``agent`` once known, and its ``last`` message so far."""

    before: frozenset[str]
    agent: str | None = None
    last: str = ""


@dataclass(frozen=True)
class Running:
    """The bundle ``tasks``, by id in order, running: those said ``finished``, the ``merges`` of
    their work by task id, and those whose work was ``held`` waiting for a merge hold to lift."""

    tasks: tuple[str, ...]
    finished: frozenset[str] = frozenset()
    merges: Mapping[str, TaskMerged] = field(default_factory=dict)
    held: frozenset[str] = frozenset()


type Bootstrap = Planning | Running
"""Where bootstrapping the docs bundle stands."""


@dataclass(frozen=True)
class Board:
    """The task list of the session ``orbit overview`` views, its ``tasks`` by id in order, and
    the ids of those whose work is ``waiting`` for a merge hold to lift."""

    tasks: Mapping[str, TaskState]
    waiting: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Bootstrapped:
    """Every bundle task finished, its work landed or written."""


@dataclass(frozen=True)
class BundleFailed:
    """Bootstrapping the docs bundle failed, as ``message`` says."""

    message: str


type BundleEnd = Bootstrapped | BundleFailed
"""How bootstrapping the docs bundle ended."""


@dataclass(frozen=True)
class BundleNext:
    """What bootstrapping does next: where it stands from now on, ``bootstrap``, the ``commands``
    it sends, the ``lines`` it prints and, once it ends, its ``end``."""

    bootstrap: Bootstrap
    commands: tuple[Command, ...] = ()
    lines: tuple[str, ...] = ()
    end: BundleEnd | None = None


type _Settled = Literal["done", "unsettled"] | BundleFailed
"""Where one bundle task stands: done, its work landed or written; still unsettled; or failed."""


def start_bootstrap(bundling: Bundling, board: Board, planner: str | None) -> BundleNext:
    """Bootstrapping the docs bundle as ``bundling`` says, with ``board`` as the task list stands
    and ``planner``, the planner's agent, if one is open: set the planner's depth to
    ``autonomous`` and ask it for the bundle."""
    before = frozenset(task.id for task in board.tasks.values() if task.status == "draft")
    commands = (
        SetPlannerDepth(depth="autonomous"),
        SendMessage(agent=PLANNER, text=_ASKS.get(bundling, BESIDE)),
    )
    return BundleNext(Planning(before, planner), commands, (PLANNING,))


def take_bundle_event(bootstrap: Bootstrap, event: Event, board: Board) -> BundleNext:
    """What bootstrapping at ``bootstrap`` does on ``event``, with ``board`` as the task list
    stands."""
    if isinstance(bootstrap, Planning):
        return _take_planning(bootstrap, event, board)
    if isinstance(event, TaskMerged) and event.task_id in bootstrap.tasks:
        merges = {**bootstrap.merges, event.task_id: event}
        return follow_bundle(replace(bootstrap, merges=merges), board)
    return BundleNext(bootstrap)


def _take_planning(planning: Planning, event: Event, board: Board) -> BundleNext:
    """What the planner's bootstrap turn at ``planning`` does on ``event``: notes the planner's
    agent and its messages, and accepts its drafts and runs them once its turn ends."""
    match event:
        case AgentStarted():
            return BundleNext(_note_planner(planning, event))
        case AssistantMessage() | TurnFinished() if _is_planner(planning, event.agent_id):
            return _hear_planner(planning, event, board)
        case _:
            return BundleNext(planning)


def _note_planner(planning: Planning, started: AgentStarted) -> Planning:
    """``planning`` knowing the planner's agent, if ``started`` is it starting."""
    is_planner = (started.role, started.task_id) == (PLANNER, PLAN_TASK)
    return replace(planning, agent=started.agent_id) if is_planner else planning


def _is_planner(planning: Planning, agent: str | None) -> bool:
    """Whether ``agent`` is the planner's, as ``planning`` knows it."""
    return agent is not None and agent == planning.agent


def _hear_planner(
    planning: Planning, event: AssistantMessage | TurnFinished, board: Board
) -> BundleNext:
    """What the planner's bootstrap turn at ``planning`` does on the planner's ``event``: notes
    its message, or, once its turn completes, runs its drafts as ``board`` has them; fails if
    its turn ends uncompleted, its drafts unfinished."""
    if isinstance(event, AssistantMessage):
        return BundleNext(replace(planning, last=event.text))
    if event.reason != "completed":
        return BundleNext(planning, end=BundleFailed(UNFINISHED_PLAN.format(reason=event.reason)))
    return _run_drafts(planning, board)


def _run_drafts(planning: Planning, board: Board) -> BundleNext:
    """Accept each draft the planner proposed in its turn, as ``planning`` and ``board`` have
    them, then run them; fails, with the planner's last message, when it proposed none."""
    drafts = tuple(task.id for task in board.tasks.values() if _is_new_draft(planning, task))
    if not drafts:
        return BundleNext(planning, end=BundleFailed(NO_DRAFTS.format(message=planning.last)))
    accepts = tuple(AcceptTask(task_id=draft) for draft in drafts)
    return BundleNext(Running(drafts), (*accepts, RunTasks()), (_word_running(len(drafts)),))


def _is_new_draft(planning: Planning, task: TaskState) -> bool:
    """Whether ``task`` is a draft the planner proposed in the turn ``planning`` follows."""
    is_planners = task.status == "draft" and task.proposed_by == PLANNER
    return is_planners and task.id not in planning.before


def _word_running(count: int) -> str:
    """What says ``count`` bundle tasks run."""
    return f"Running {count} bundle task…" if count == 1 else f"Running {count} bundle tasks…"


def follow_bundle(bootstrap: Bootstrap, board: Board) -> BundleNext:
    """What bootstrapping at ``bootstrap`` does as ``board`` stands now: say each bundle task
    that finished, and end once all have, or once one failed."""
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
    """Bootstrapping at ``running`` saying each bundle task ``settled`` says is done, in order,
    then ending once one failed, or once every one is done."""
    done = tuple(task_id for task_id, end in settled.items() if end == "done")
    lines = tuple(f"Done: {_title(board.tasks[task_id])}" for task_id in done)
    finished = replace(running, finished=running.finished | frozenset(done))
    return BundleNext(finished, lines=lines, end=_end_bundle(finished, settled.values()))


def _end_bundle(running: Running, settled: Iterable[_Settled]) -> BundleEnd | None:
    """How bootstrapping at ``running`` ended, as its unfinished tasks ``settled``: failed as the
    first failure says, done once every task is, or not yet."""
    failure = next((end for end in settled if isinstance(end, BundleFailed)), None)
    if failure is not None:
        return failure
    return Bootstrapped() if len(running.finished) == len(running.tasks) else None


def _settle(running: Running, board: Board, task_id: str) -> _Settled:
    """Where bundle task ``task_id`` stands at ``running``, with ``board`` as the list stands:
    done once it completed and its work merged, or was written in place; failed if it ended
    otherwise, its work didn't land, or it left the list."""
    task = board.tasks.get(task_id)
    if task is None:
        return BundleFailed(TASK_REMOVED)
    if task.status in _UNFINISHED:
        return "unsettled"
    if task.status != "completed":
        return BundleFailed(_word_failure(task))
    return _settle_landing(running, board, task)


def _settle_landing(running: Running, board: Board, task: TaskState) -> _Settled:
    """Where the completed bundle ``task``'s work stands at ``running``: done once merged, or
    written in place without waiting for a merge hold; unsettled while it waits; failed if it
    didn't merge, or stopped waiting without merging."""
    merge = running.merges.get(task.id)
    if merge is not None:
        return "done" if merge.result == "merged" else BundleFailed(_word_unlanded(task, merge))
    if task.id in board.waiting:
        return "unsettled"
    if task.id in running.held:
        return BundleFailed(f"{_name(task)} stopped waiting on the merge hold without landing.")
    return "done"


def _word_failure(task: TaskState) -> str:
    """What says the bundle ``task`` ended without its work done, and why, if it says."""
    ending = f"{_name(task)} {_ENDINGS.get(task.status, 'ended')}"
    return f"{ending}: {task.reason}" if task.reason else f"{ending}."


def _word_unlanded(task: TaskState, merge: TaskMerged) -> str:
    """What says the bundle ``task``'s work didn't land, as ``merge`` says."""
    return f"{_name(task)} didn't land: {merge.detail or merge.result}"


def _name(task: TaskState) -> str:
    """The bundle ``task``, named by its title."""
    return f'The bundle task "{_title(task)}"'


def _title(task: TaskState) -> str:
    """The title of ``task``: its prompt's first line, without control characters."""
    lines = task.task.prompt.strip().splitlines() or [task.id]
    return strip_controls(lines[0].strip())


def find_bundle_agent(
    bootstrap: Bootstrap, tasks: Iterable[TaskState], agents: Mapping[str, str]
) -> str | None:
    """The agent working on bootstrapping at ``bootstrap``: the planner's, while it plans, else
    the one in ``agents``, by task id, on the bundle task among ``tasks`` running; none if none
    is known."""
    if isinstance(bootstrap, Planning):
        return bootstrap.agent
    working = (agents.get(task.id) for task in tasks if _is_working(bootstrap, task))
    return next((agent for agent in working if agent is not None), None)


def _is_working(running: Running, task: TaskState) -> bool:
    """Whether ``task`` is one of the bundle tasks ``running`` follows, and running."""
    return task.id in running.tasks and task.status in {"running", "verifying"}
