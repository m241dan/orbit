from collections.abc import Sequence

from orbit.protocol.events import TaskListChanged
from orbit.protocol.models import TaskState


def replace_task(tasks: Sequence[TaskState], task: TaskState) -> tuple[TaskState, ...]:
    return tuple(task if state.id == task.id else state for state in tasks)


def apply_list_change(tasks: Sequence[TaskState], change: TaskListChanged) -> tuple[TaskState, ...]:
    """``tasks`` as ``change`` leaves them: ``change.order``'s tasks, each its changed one or else
    the one ``tasks`` holds, leaving out any id neither holds."""
    known = {state.id: state for state in (*tasks, *change.changed)}
    return tuple(known[task_id] for task_id in change.order if task_id in known)
