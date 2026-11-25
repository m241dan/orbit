"""A session's task rows: applying changes to them, as the store applies them, and reading a
record back with them."""

import json
from collections.abc import Sequence
from typing import Any

from orbit.agent.domain.sessions import (
    SessionRecord,
    Unreadable,
    parse_record,
    record_json,
    task_json,
)
from orbit.agent.domain.task_rows import TaskRow, TaskRows
from orbit.protocol import TaskState


def rows_applied(tasks: Sequence[TaskState], changes: TaskRows) -> tuple[TaskState, ...]:
    """``tasks``, as rows at their places in run order, with ``changes`` written, moved and
    removed, back in run order."""
    rows = {state.id: TaskRow(index, state) for index, state in enumerate(tasks)}
    kept = {task_id: row for task_id, row in rows.items() if task_id not in changes.removed}
    moved = {
        task_id: TaskRow(position, rows[task_id].state)
        for task_id, position in changes.moved.items()
    }
    ordered = sorted((kept | moved | dict(changes.written)).values(), key=lambda row: row.position)
    return tuple(row.state for row in ordered)


def reread(record: SessionRecord) -> SessionRecord | Unreadable:
    """``record`` as it reads back once saved, apart from its tasks' rows."""
    return parse_record(record_json(record), [task_json(state) for state in record.tasks])


def held_fields(record: SessionRecord) -> dict[str, Any]:
    """``record``'s JSON fields holding its tasks itself, as a record before version 34 did."""
    data = json.loads(record_json(record))
    assert isinstance(data, dict)
    return data | {"tasks": [json.loads(task_json(state)) for state in record.tasks]}
