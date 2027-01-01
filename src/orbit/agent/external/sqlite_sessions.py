import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from json import dumps

from orbit.agent.domain.sessions import (
    SessionRecord,
    Unreadable,
    parse_record,
    record_json,
    task_json,
)
from orbit.agent.domain.task_rows import TaskRow, TaskRows
from orbit.agent.external import sqlite_log
from orbit.agent.external.sqlite_schema import transaction


@dataclass(frozen=True)
class SavedText:
    id: str
    record: str
    tasks: tuple[str, ...]


def save(
    connection: sqlite3.Connection,
    workspace: str,
    record: SessionRecord,
    changed: TaskRows | None = None,
) -> None:
    """Save ``record`` with its tasks, writing only the rows ``changed`` names when given, and
    every task of ``record`` in place of those saved when not."""
    with transaction(connection):
        connection.execute(
            """INSERT INTO sessions (workspace_id, id, name, last_active, record)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (workspace_id, id) DO UPDATE SET
                name = excluded.name, last_active = excluded.last_active,
                record = excluded.record
            """,
            (
                workspace,
                record.id,
                record.name,
                record.last_active.isoformat(),
                record_json(record),
            ),
        )
        if changed is None:
            _replace_tasks(connection, workspace, record)
        else:
            _change_tasks(connection, workspace, record.id, changed)


def load(
    connection: sqlite3.Connection, workspace: str, session_id: str
) -> SessionRecord | Unreadable:
    row = connection.execute(
        "SELECT record FROM sessions WHERE workspace_id = ? AND id = ?",
        (workspace, session_id),
    ).fetchone()
    if row is None:
        return Unreadable("it isn't saved")
    tasks = connection.execute(
        """SELECT task FROM session_tasks WHERE workspace_id = ? AND session_id = ?
        ORDER BY position""",
        (workspace, session_id),
    )
    return parse_record(str(row[0]), [str(text) for (text,) in tasks])


def list_sessions(
    connection: sqlite3.Connection, workspace: str, only: str | None = None
) -> list[SavedText]:
    """The text of the workspace ``workspace``'s sessions, or of only the session ``only``, by
    id, each with its tasks in order."""
    key = (workspace,) if only is None else (workspace, only)
    id_is, session_id_is = ("", "") if only is None else ("AND id = ?", "AND session_id = ?")
    rows = connection.execute(
        f"SELECT id, record FROM sessions WHERE workspace_id = ? {id_is} ORDER BY id",
        key,
    ).fetchall()
    tasks = connection.execute(
        f"""SELECT session_id, task FROM session_tasks
        WHERE workspace_id = ? {session_id_is} ORDER BY session_id, position""",
        key,
    )
    grouped = _group_by_session((str(session_id), str(text)) for session_id, text in tasks)
    return [
        SavedText(str(session_id), str(text), grouped.get(str(session_id), ()))
        for session_id, text in rows
    ]


def list_task_texts(
    connection: sqlite3.Connection,
    workspace: str,
    excluding: str,
    active_after: datetime | None,
) -> dict[str, tuple[str, ...]]:
    """The text of the tasks of the workspace ``workspace``'s sessions but ``excluding``, by
    session id, each in order, only of those last active from the millisecond ``active_after``
    falls in when given; sessions without tasks are left out."""
    if active_after is None:
        tasks = connection.execute(
            """SELECT session_id, task FROM session_tasks
            WHERE workspace_id = ? AND session_id != ? ORDER BY session_id, position""",
            (workspace, excluding),
        )
    else:
        tasks = connection.execute(
            """SELECT session_tasks.session_id, session_tasks.task
            FROM sessions JOIN session_tasks
                ON session_tasks.workspace_id = sessions.workspace_id
                AND session_tasks.session_id = sessions.id
            WHERE sessions.workspace_id = ? AND sessions.id != ?
                AND julianday(sessions.last_active) >= julianday(?)
            ORDER BY session_tasks.session_id, session_tasks.position""",
            (workspace, excluding, active_after.isoformat()),
        )
    return _group_by_session((str(session_id), str(text)) for session_id, text in tasks)


def list_landed_texts(
    connection: sqlite3.Connection, workspace: str, excluding: str, prefix: str
) -> list[tuple[str, str]]:
    """The commit and end time, as saved, of each task of the workspace ``workspace``'s sessions
    but ``excluding`` that landed as a commit starting with ``prefix``; rows that aren't JSON,
    or lack either, are left out."""
    rows = connection.execute(
        """WITH landed AS (
            SELECT
                CASE WHEN json_valid(task) THEN task ->> '$.commit' END AS commit_name,
                CASE WHEN json_valid(task) THEN task ->> '$.ended_at' END AS ended_at
            FROM session_tasks
            WHERE workspace_id = ? AND session_id != ? AND instr(task, ?) > 0
        )
        SELECT commit_name, ended_at FROM landed
        WHERE typeof(commit_name) = 'text' AND typeof(ended_at) = 'text'
            AND substr(commit_name, 1, ?) = ?""",
        (workspace, excluding, dumps(prefix, ensure_ascii=False)[1:-1], len(prefix), prefix),
    )
    return [(str(commit), str(ended_at)) for commit, ended_at in rows]


def delete(connection: sqlite3.Connection, workspace: str, session_id: str) -> None:
    """Delete the session ``session_id`` with its tasks, its finding proofs and details, its
    scenarios with their histories and its event log, in one transaction."""
    with transaction(connection):
        sqlite_log.forget_log(connection, workspace, session_id)
        connection.execute(
            "DELETE FROM finding_proofs WHERE workspace_id = ? AND session_id = ?",
            (workspace, session_id),
        )
        connection.execute(
            "DELETE FROM finding_details WHERE workspace_id = ? AND session_id = ?",
            (workspace, session_id),
        )
        connection.execute(
            "DELETE FROM scenario_history WHERE workspace_id = ? AND session_id = ?",
            (workspace, session_id),
        )
        connection.execute(
            "DELETE FROM scenarios WHERE workspace_id = ? AND session_id = ?",
            (workspace, session_id),
        )
        connection.execute(
            "DELETE FROM session_tasks WHERE workspace_id = ? AND session_id = ?",
            (workspace, session_id),
        )
        connection.execute(
            "DELETE FROM sessions WHERE workspace_id = ? AND id = ?",
            (workspace, session_id),
        )


def _replace_tasks(connection: sqlite3.Connection, workspace: str, record: SessionRecord) -> None:
    connection.execute(
        "DELETE FROM session_tasks WHERE workspace_id = ? AND session_id = ?",
        (workspace, record.id),
    )
    rows = (TaskRow(position, state) for position, state in enumerate(record.tasks))
    connection.executemany(
        """INSERT INTO session_tasks (workspace_id, session_id, task_id, position, task)
        VALUES (?, ?, ?, ?, ?)""",
        _build_task_columns(workspace, record.id, rows),
    )


def _change_tasks(
    connection: sqlite3.Connection, workspace: str, session_id: str, changed: TaskRows
) -> None:
    connection.executemany(
        """INSERT INTO session_tasks (workspace_id, session_id, task_id, position, task)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (workspace_id, session_id, task_id) DO UPDATE SET
            position = excluded.position, task = excluded.task""",
        _build_task_columns(workspace, session_id, changed.written.values()),
    )
    connection.executemany(
        """UPDATE session_tasks SET position = ?
        WHERE workspace_id = ? AND session_id = ? AND task_id = ?""",
        [(position, workspace, session_id, task_id) for task_id, position in changed.moved.items()],
    )
    connection.executemany(
        """DELETE FROM session_tasks
        WHERE workspace_id = ? AND session_id = ? AND task_id = ?""",
        [(workspace, session_id, task_id) for task_id in changed.removed],
    )


def _build_task_columns(
    workspace: str, session_id: str, rows: Iterable[TaskRow]
) -> list[tuple[str, str, str, int, str]]:
    return [
        (workspace, session_id, row.state.id, row.position, task_json(row.state)) for row in rows
    ]


def _group_by_session(tasks: Iterable[tuple[str, str]]) -> dict[str, tuple[str, ...]]:
    return {
        session_id: tuple(text for _, text in pairs)
        for session_id, pairs in groupby(tasks, key=lambda pair: pair[0])
    }
