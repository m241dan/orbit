"""The rows a saved session keeps its tasks in, one per task, and the changes to them still to be
written: so saving a change to one task writes that task's row, however long the board grows."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from orbit.protocol import TaskState


@dataclass(frozen=True)
class TaskRow:
    """A task's row: its ``state``, at ``position`` in run order, from 0."""

    position: int
    state: TaskState


@dataclass(frozen=True)
class TaskRows:
    """Changes to a session's task rows: the rows ``written``, by task id, for tasks added or
    changed, the new positions of the tasks ``moved`` in run order and otherwise unchanged, by
    task id, and the ids of the tasks ``removed``. No id is in more than one."""

    written: Mapping[str, TaskRow] = field(default_factory=dict)
    moved: Mapping[str, int] = field(default_factory=dict)
    removed: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        """Whether there's any change."""
        return bool(self.written) or bool(self.moved) or bool(self.removed)


NO_ROWS = TaskRows()
"""No change to a session's task rows."""


def merge_rows(earlier: TaskRows, later: TaskRows) -> TaskRows:
    """The changes ``earlier``, then ``later``, made as one: a row ``later`` writes or removes
    replaces what ``earlier`` did to it, and a row ``earlier`` writes that ``later`` moves is
    written at its new position."""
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
