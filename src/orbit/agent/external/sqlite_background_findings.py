import sqlite3
from collections.abc import Collection
from datetime import datetime

from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.sqlite_usage import stored_time


def list_reported(connection: sqlite3.Connection, workspace: str, set_name: str) -> frozenset[str]:
    rows = connection.execute(
        "SELECT key FROM background_findings WHERE workspace_id = ? AND set_name = ?",
        (workspace, set_name),
    ).fetchall()
    return frozenset(str(key) for (key,) in rows)


def mark_reported(
    connection: sqlite3.Connection,
    workspace: str,
    set_name: str,
    keys: Collection[str],
    at: datetime,
) -> None:
    """Record ``keys`` reported for the set ``set_name`` of the workspace ``workspace`` at
    ``at``, in one transaction, keeping the first time of a key already recorded."""
    reported_at = stored_time(at)
    with transaction(connection):
        connection.executemany(
            """INSERT INTO background_findings (workspace_id, set_name, key, reported_at)
            VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            [(workspace, set_name, key, reported_at) for key in keys],
        )


def forget(
    connection: sqlite3.Connection, workspace: str, set_name: str, keys: Collection[str]
) -> None:
    with transaction(connection):
        connection.executemany(
            "DELETE FROM background_findings WHERE workspace_id = ? AND set_name = ? AND key = ?",
            [(workspace, set_name, key) for key in keys],
        )
