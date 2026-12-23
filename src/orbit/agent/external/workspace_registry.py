import asyncio
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from orbit.agent.domain.fingerprints import fingerprints_match, lookalikes_note, reattached_note
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.agent.external import sqlite_pairs
from orbit.agent.external.repository import git_top_level, workspace_fingerprint
from orbit.agent.external.sqlite_schema import transaction, workspace_tables
from orbit.agent.external.sqlite_store import SqliteStore


@dataclass(frozen=True)
class Registered:
    workspace_id: str
    note: str | None = None


def register(connection: sqlite3.Connection, path: Path, fingerprint: str | None) -> Registered:
    with transaction(connection):
        moved = [] if _known(connection, path) else _moved(connection, fingerprint)
        if len(moved) == 1:
            return _reattached(connection, path, fingerprint, moved[0])
        note = lookalikes_note(str(path), [old for _, old in moved]) if moved else None
        return Registered(_upserted(connection, path, fingerprint), note)


def _known(connection: sqlite3.Connection, path: Path) -> bool:
    found = connection.execute("SELECT 1 FROM workspaces WHERE path = ?", (str(path),))
    return found.fetchone() is not None


def _moved(connection: sqlite3.Connection, fingerprint: str | None) -> list[tuple[str, str]]:
    if fingerprint is None:
        return []
    rows = connection.execute(
        "SELECT id, path, fingerprint FROM workspaces WHERE fingerprint IS NOT NULL ORDER BY path"
    )
    return [
        (str(workspace_id), str(path))
        for workspace_id, path, theirs in rows.fetchall()
        if fingerprints_match(fingerprint, str(theirs)) and not Path(path).exists()
    ]


def _reattached(
    connection: sqlite3.Connection, path: Path, fingerprint: str | None, moved: tuple[str, str]
) -> Registered:
    workspace_id, old = moved
    connection.execute(
        "UPDATE workspaces SET path = ?, fingerprint = ?, name = ?, managed = 0 WHERE id = ?",
        (str(path), fingerprint, path.name, workspace_id),
    )
    return Registered(workspace_id, reattached_note(old, str(path)))


def _upserted(connection: sqlite3.Connection, path: Path, fingerprint: str | None) -> str:
    (workspace_id,) = connection.execute(
        """INSERT INTO workspaces (id, path, fingerprint, name) VALUES (?, ?, ?, ?)
        ON CONFLICT (path) DO UPDATE SET fingerprint = excluded.fingerprint
        RETURNING id""",
        (uuid.uuid4().hex, str(path), fingerprint, path.name),
    ).fetchone()
    return str(workspace_id)


def _served(connection: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = connection.execute("SELECT id, path FROM workspaces WHERE served ORDER BY path")
    return [(str(workspace_id), str(path)) for workspace_id, path in rows]


def _latest_added(connection: sqlite3.Connection) -> str | None:
    found = connection.execute(
        """SELECT path FROM workspaces WHERE served AND added_at IS NOT NULL
        ORDER BY added_at DESC, rowid DESC LIMIT 1"""
    ).fetchone()
    return None if found is None else str(found[0])


def _set_served(connection: sqlite3.Connection, workspace_id: str, served: bool) -> None:
    if not served:
        connection.execute("UPDATE workspaces SET served = 0 WHERE id = ?", (workspace_id,))
        return
    now = datetime.now(UTC).isoformat(timespec="microseconds")
    connection.execute(
        "UPDATE workspaces SET served = 1, added_at = ? WHERE id = ?", (now, workspace_id)
    )


def _restore_served(connection: sqlite3.Connection, workspace_id: str) -> None:
    connection.execute("UPDATE workspaces SET served = 1 WHERE id = ?", (workspace_id,))


def _set_managed(connection: sqlite3.Connection, workspace_id: str) -> None:
    connection.execute("UPDATE workspaces SET managed = 1 WHERE id = ?", (workspace_id,))


_BY_ID = "SELECT id, path, served, managed FROM workspaces WHERE id = ?"
_BY_PATH = "SELECT id, path, served, managed FROM workspaces WHERE path = ?"


def _found(connection: sqlite3.Connection, query: str, key: str) -> RegisteredWorkspace | None:
    found = connection.execute(query, (key,)).fetchone()
    if found is None:
        return None
    workspace_id, path, served, managed = found
    return RegisteredWorkspace(str(workspace_id), str(path), bool(served), bool(managed))


def _purge(connection: sqlite3.Connection, workspace_id: str) -> int:
    with transaction(connection):
        (sessions,) = connection.execute(
            "SELECT count(*) FROM sessions WHERE workspace_id = ?", (workspace_id,)
        ).fetchone()
        for table in workspace_tables(connection):
            connection.execute(f"DELETE FROM {table} WHERE workspace_id = ?", (workspace_id,))
        sqlite_pairs.delete_of_workspace(connection, workspace_id)
        connection.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))
    return int(sessions)


def _path(connection: sqlite3.Connection, workspace_id: str) -> str | None:
    row = connection.execute("SELECT path FROM workspaces WHERE id = ?", (workspace_id,))
    found = row.fetchone()
    return None if found is None else str(found[0])


def _workspace_path(key: str) -> str:
    path = str(Path(key).resolve())
    return git_top_level(path) or path


class WorkspaceRegistry:
    """Each call raises :class:`StoreError`, naming the database, when the database fails."""

    def __init__(self, store: SqliteStore) -> None:
        self._store = store

    async def find_or_register(self, workspace: str) -> Registered:
        path = await asyncio.to_thread(Path(workspace).resolve)
        fingerprint = await asyncio.to_thread(workspace_fingerprint, workspace)
        message = f"Couldn't register the workspace {workspace} in"
        return await self._store.run(
            message, lambda connection: register(connection, path, fingerprint)
        )

    async def served(self) -> list[tuple[str, str]]:
        return await self._store.run("Couldn't list the served workspaces in", _served)

    async def latest_added(self) -> str | None:
        return await self._store.run("Couldn't find the latest added workspace in", _latest_added)

    async def set_served(self, workspace_id: str, served: bool) -> None:
        message = f"Couldn't mark whether the workspace {workspace_id} is served in"
        await self._store.run(
            message, lambda connection: _set_served(connection, workspace_id, served)
        )

    async def restore_served(self, workspace_id: str) -> None:
        message = f"Couldn't mark the workspace {workspace_id} served again in"
        await self._store.run(message, lambda connection: _restore_served(connection, workspace_id))

    async def set_managed(self, workspace_id: str) -> None:
        message = f"Couldn't mark the workspace {workspace_id} managed in"
        await self._store.run(message, lambda connection: _set_managed(connection, workspace_id))

    async def path(self, workspace_id: str) -> str | None:
        message = f"Couldn't look up the workspace {workspace_id} in"
        return await self._store.run(message, lambda connection: _path(connection, workspace_id))

    async def workspace(self, workspace_id: str) -> RegisteredWorkspace | None:
        message = f"Couldn't look up the workspace {workspace_id} in"
        return await self._store.run(
            message, lambda connection: _found(connection, _BY_ID, workspace_id)
        )

    async def find(self, key: str) -> RegisteredWorkspace | None:
        found = await self.workspace(key)
        if found is not None:
            return found
        path = await asyncio.to_thread(_workspace_path, key)
        message = f"Couldn't look up the workspace {key} in"
        return await self._store.run(message, lambda connection: _found(connection, _BY_PATH, path))

    async def purge(self, workspace_id: str) -> int:
        """Delete every record of the workspace ``workspace_id`` and then its registration, in
        one transaction."""
        message = f"Couldn't delete the workspace {workspace_id} from"
        return await self._store.run(message, lambda connection: _purge(connection, workspace_id))
