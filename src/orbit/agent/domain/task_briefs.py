from collections.abc import Iterable

from orbit.protocol import (
    ENDED_FOR_GOOD_STATUSES,
    Event,
    EventEnvelope,
    Snapshot,
    TaskChanged,
    TaskListChanged,
    TasksChanged,
    TaskStarted,
    TaskState,
    extract_title,
)


def shorten_tasks(event: Event) -> Event:
    """``event`` with each task it lists that ended for good brief, but for those a Snapshot's
    transcript starts."""
    match event:
        case Snapshot():
            return _shorten_all(event, find_started(event.transcript))
        case TasksChanged():
            return _shorten_all(event, frozenset())
        case TaskListChanged() | TaskChanged():
            return _shorten_changed(event)
        case _:
            return event


def _shorten_changed(event: TaskListChanged | TaskChanged) -> Event:
    if isinstance(event, TaskChanged):
        return event.model_copy(update={"task": _shorten(event.task)})
    return event.model_copy(update={"changed": tuple(_shorten(state) for state in event.changed)})


def find_started(envelopes: Iterable[EventEnvelope]) -> frozenset[str]:
    payloads = [envelope.payload for envelope in envelopes]
    return frozenset(event.task_id for event in payloads if isinstance(event, TaskStarted))


def _shorten_all[E: (Snapshot, TasksChanged)](event: E, whole: frozenset[str]) -> E:
    tasks = tuple(state if state.id in whole else _shorten(state) for state in event.tasks)
    return event.model_copy(update={"tasks": tasks})


def _shorten(state: TaskState) -> TaskState:
    title = extract_title(state.task.prompt)
    if state.status not in ENDED_FOR_GOOD_STATUSES or title in ("", state.task.prompt):
        return state
    task = state.task.model_copy(update={"prompt": title})
    return state.model_copy(update={"task": task, "brief": True})
