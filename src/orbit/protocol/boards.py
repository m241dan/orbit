from collections.abc import Sequence

from orbit.protocol.models import TaskState


def replace_task(tasks: Sequence[TaskState], task: TaskState) -> tuple[TaskState, ...]:
    return tuple(task if state.id == task.id else state for state in tasks)
