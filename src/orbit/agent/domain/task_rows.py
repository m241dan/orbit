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
    changed, or moved in run order, and the ids of the tasks ``removed``. No id is in both."""

    written: Mapping[str, TaskRow] = field(default_factory=dict)
    removed: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        """Whether there's any change."""
        return bool(self.written) or bool(self.removed)


NO_ROWS = TaskRows()
"""No change to a session's task rows."""


def merge_rows(earlier: TaskRows, later: TaskRows) -> TaskRows:
    """The changes ``earlier``, then ``later``, made as one: a row ``later`` writes or removes
    replaces what ``earlier`` did to it."""
    kept = {
        task_id: row for task_id, row in earlier.written.items() if task_id not in later.removed
    }
    return TaskRows(
        written=kept | dict(later.written),
        removed=(earlier.removed - later.written.keys()) | later.removed,
    )
