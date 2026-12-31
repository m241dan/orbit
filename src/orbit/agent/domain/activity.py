from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto

from orbit.agent.domain.memory import MemoryWait
from orbit.protocol import PLANNER
from orbit.protocol import Activity as Reported
from orbit.wording import join_in_words, noun


class Running(Enum):
    TASKS = auto()
    LANES = auto()
    REVIEW = auto()
    PLANNER = auto()


_DOING = {
    Running.TASKS: "tasks are running",
    Running.LANES: "a task is running in its own lane",
    Running.REVIEW: "a review is running",
}

_TO_STOP = {
    Running.TASKS: "Press ctrl+s to stop them.",
    Running.LANES: "Press c on it in the agents pane to stop it.",
    Running.REVIEW: "Press c on it in the agents pane to stop it.",
}


def answering(roles: Sequence[str]) -> str:
    return (
        f"{join_in_words([f'the {role}' for role in roles])} {noun(len(roles), 'is', 'are')}"
        " answering"
    )


def _stopping(roles: Sequence[str]) -> str:
    return f"Press ctrl+x to stop {noun(len(roles), 'it', 'them')}."


def _refusal(work: str, to_stop: str) -> str:
    return f"Can't switch: {work}. {to_stop}"


TASKS_RUNNING = _refusal(_DOING[Running.TASKS], _TO_STOP[Running.TASKS])
LANE_TASK_RUNNING = _refusal(_DOING[Running.LANES], _TO_STOP[Running.LANES])
REVIEW_RUNNING = _refusal(_DOING[Running.REVIEW], _TO_STOP[Running.REVIEW])
PLANNER_ANSWERING = _refusal(answering((PLANNER,)), _stopping((PLANNER,)))


@dataclass(frozen=True)
class CheckPlace:
    task_id: str | None
    position: int


@dataclass(frozen=True)
class Activity:
    """What's in progress in a session. ``task_id`` and ``reviewing`` are none while they aren't
    known, and ``reviewing`` is empty for a review of no particular task, such as a super review."""

    tasks: bool = False
    review: bool = False
    answering: tuple[str, ...] = ()
    task_id: str | None = None
    reviewing: tuple[str, ...] | None = None
    waiting_for_coder: int | None = None
    coders_busy: int | None = None
    waiting_for_checks: tuple[CheckPlace, ...] = ()
    checks_busy: int | None = None
    lane_tasks: tuple[str, ...] = ()
    waiting_for_memory: tuple[MemoryWait, ...] = ()

    @property
    def running(self) -> bool:
        return first_running(self) is not None


def is_idle_but_for(activity: Activity, background: Callable[[str], bool]) -> bool:
    held = tuple(task_id for task_id in activity.lane_tasks if not background(task_id))
    return not replace(activity, lane_tasks=held).running


def first_running(activity: Activity) -> Running | None:
    kinds = (
        (activity.tasks, Running.TASKS),
        (bool(activity.lane_tasks), Running.LANES),
        (activity.review, Running.REVIEW),
        (bool(activity.answering), Running.PLANNER),
    )
    return next((kind for runs, kind in kinds if runs), None)


def doing(activity: Activity) -> str | None:
    said = _said(activity)
    return None if said is None else said[0]


def switch_refusal(activity: Activity) -> str | None:
    said = _said(activity)
    return None if said is None else _refusal(*said)


def _said(activity: Activity) -> tuple[str, str] | None:
    kind = first_running(activity)
    if kind is Running.PLANNER:
        return answering(activity.answering), _stopping(activity.answering)
    return None if kind is None else (_DOING[kind], _TO_STOP[kind])


def reported(activity: Activity) -> tuple[Reported, ...]:
    """What's in progress in ``activity`` as connections are told it, in order: the task run,
    the waits for a coder, checks and memory, the lane tasks, the review and the planner's turn."""
    task_run = activity.tasks and activity.task_id is not None
    position, busy = activity.waiting_for_coder, activity.coders_busy
    waiting = Reported(kind="waiting_for_coder", position=position, busy=busy)
    entries = (
        (task_run, (Reported(kind="task_run", task_id=activity.task_id),)),
        (position is not None, (waiting,)),
        (True, _check_waits(activity.waiting_for_checks, activity.checks_busy)),
        (True, _report_memory_waits(activity.waiting_for_memory)),
        (True, tuple(Reported(kind="task_run", task_id=task) for task in activity.lane_tasks)),
        (activity.review, _reviews(activity.reviewing)),
        (bool(activity.answering), (Reported(kind="planner"),)),
    )
    return tuple(entry for runs, group in entries if runs for entry in group)


def _check_waits(places: tuple[CheckPlace, ...], busy: int | None) -> tuple[Reported, ...]:
    firsts = {place.task_id: place for place in reversed(places)}
    told = sorted(firsts.values(), key=lambda place: place.position)
    return tuple(
        Reported(
            kind="waiting_for_checks", task_id=place.task_id, position=place.position, busy=busy
        )
        for place in told
    )


def _report_memory_waits(waits: tuple[MemoryWait, ...]) -> tuple[Reported, ...]:
    return tuple(
        Reported(
            kind="waiting_for_memory",
            task_id=wait.task_id,
            free_bytes=wait.free.bytes,
            needed_bytes=wait.needed.bytes,
            work=wait.work,
            pod_places=wait.pod_places,
        )
        for wait in waits
    )


def _reviews(reviewing: tuple[str, ...] | None) -> tuple[Reported, ...]:
    if reviewing is None:
        return ()
    if not reviewing:
        return (Reported(kind="review"),)
    return tuple(Reported(kind="review", task_id=task_id) for task_id in reviewing)
