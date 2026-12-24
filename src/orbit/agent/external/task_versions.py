import hashlib
import json
import sqlite3
from dataclasses import dataclass

from orbit.protocol import EventEnvelope, ProtocolError, TasksChanged, encode

_OPENING = '"tasks":['

type LogKey = tuple[str, str]


@dataclass(frozen=True)
class TaskList:
    """The text of a ``TasksChanged`` in its envelope, as ``shell``, the text with no task in its
    list, and each task's own text, in order."""

    shell: str
    tasks: tuple[str, ...]


def split_list(envelope: EventEnvelope, listed: TasksChanged) -> TaskList:
    """``envelope``, whose payload is ``listed``, split so :func:`join_list` gives its encoding,
    letter for letter."""
    empty = listed.model_copy(update={"tasks": ()})
    shell = encode(envelope.model_copy(update={"payload": empty}))
    return TaskList(shell, tuple(state.model_dump_json() for state in listed.tasks))


def join_list(split: TaskList) -> str:
    head, opening, tail = split.shell.partition(_OPENING)
    return f"{head}{opening}{','.join(split.tasks)}{tail}"


def keep_versions(
    connection: sqlite3.Connection, key: LogKey, tasks: tuple[str, ...]
) -> tuple[str, int]:
    """Keep each of ``tasks`` the session ``key`` names doesn't hold yet, within the caller's
    transaction; returns the ids of them all, in order, as a JSON array, and the bytes added."""
    kept = [_keep_version(connection, key, text) for text in tasks]
    ids = json.dumps([version_id for version_id, _ in kept], separators=(",", ":"))
    return ids, sum(size for _, size in kept)


def _keep_version(connection: sqlite3.Connection, key: LogKey, text: str) -> tuple[int, int]:
    encoded = text.encode()
    named = (*key, hashlib.sha256(encoded).digest())
    held = connection.execute(
        "SELECT id FROM task_versions WHERE workspace_id = ? AND session_id = ? AND digest = ?",
        named,
    ).fetchone()
    if held is not None:
        return int(held[0]), 0
    (version_id,) = connection.execute(
        """INSERT INTO task_versions (workspace_id, session_id, digest, json)
        VALUES (?, ?, ?, ?) RETURNING id""",
        (*named, text),
    ).fetchone()
    return int(version_id), len(encoded)


def restore_list(connection: sqlite3.Connection, shell: str, version_ids: str) -> str:
    """The text ``shell`` and the versions ``version_ids`` were split from. Raises
    :class:`ProtocolError` when one of them is gone."""
    rows = connection.execute(
        """SELECT kept.json FROM json_each(?) AS listed
        LEFT JOIN task_versions AS kept ON kept.id = listed.value ORDER BY listed.key""",
        (version_ids,),
    ).fetchall()
    tasks = tuple(text for (text,) in rows if text is not None)
    if len(tasks) < len(rows):
        raise ProtocolError(f"{len(rows) - len(tasks)} of its tasks' versions are gone")
    return join_list(TaskList(shell, tasks))


def drop_unlisted(connection: sqlite3.Connection, key: LogKey) -> None:
    """Delete the versions no list of the session ``key`` names holds, within the caller's
    transaction."""
    connection.execute(
        """DELETE FROM task_versions WHERE workspace_id = ?1 AND session_id = ?2
        AND id NOT IN (SELECT listed.value FROM events, json_each(events.version_ids) AS listed
            WHERE events.workspace_id = ?1 AND events.session_id = ?2)""",
        key,
    )
