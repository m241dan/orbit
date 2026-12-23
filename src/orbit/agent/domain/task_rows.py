from collections.abc import Mapping
from dataclasses import dataclass, field

from orbit.protocol import TaskState


@dataclass(frozen=True)
class TaskRow:
    position: int
    state: TaskState


@dataclass(frozen=True)
class TaskRows:
    """No task id is in more than one of ``written``, ``moved`` and ``removed``."""

    written: Mapping[str, TaskRow] = field(default_factory=dict)
    moved: Mapping[str, int] = field(default_factory=dict)
    removed: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.written) or bool(self.moved) or bool(self.removed)


NO_ROWS = TaskRows()


def merge_rows(earlier: TaskRows, later: TaskRows) -> TaskRows:
    kept = {
        task_id: TaskRow(later.moved.get(task_id, row.position), row.state)
        for task_id, row in earlier.written.items()
        if task_id not in later.removed
    }
    written = kept | dict(later.written)
    moved = {
        task_id: position
        for task_id, position in (dict(earlier.moved) | dict(later.moved)).items()
        if task_id not in written and task_id not in later.removed
    }
    return TaskRows(
        written=written,
        moved=moved,
        removed=(earlier.removed - written.keys() - moved.keys()) | later.removed,
    )
