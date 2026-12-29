from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.ports import StorageFailed
from orbit.agent.external import sqlite_schema
from orbit.agent.external.sqlite_schema import MIGRATIONS
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_purge import purge_workspace
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from tests.store_views import database

AT = datetime(2026, 12, 29, 9, 30, tzinfo=UTC)


async def registered(store: SqliteStore, path: Path) -> str:
    path.mkdir()
    return (await WorkspaceRegistry(store).find_or_register(str(path))).workspace_id


async def test_reported_keys_outlive_the_store_that_marked_them(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.mark_findings_reported("w1", "fuzz", ("a", "b"), AT)
    await store.close()

    reopened = await SqliteStore.open(state)
    try:
        assert await reopened.list_reported_findings("w1", "fuzz") == {"a", "b"}
    finally:
        await reopened.close()


async def test_a_database_before_background_findings_upgrades_with_none_reported(
    monkeypatch: pytest.MonkeyPatch, state: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:-1])
        sqlite_schema.open_database(state / "orbit.db").close()

    store = await SqliteStore.open(state)
    try:
        assert await store.list_reported_findings("w1", "fuzz") == frozenset()
    finally:
        await store.close()
    with database(state) as connection:
        version = connection.execute("SELECT max(version) FROM schema_version").fetchone()
    assert version == (len(MIGRATIONS),)


async def test_marking_on_a_closed_store_raises_storage_failed(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.close()

    with pytest.raises(StorageFailed, match="Couldn't mark the findings of the set fuzz"):
        await store.mark_findings_reported("w1", "fuzz", ("a",), AT)


async def test_forgetting_on_a_closed_store_raises_storage_failed(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.close()

    with pytest.raises(StorageFailed, match="Couldn't forget the findings of the set fuzz"):
        await store.forget_findings("w1", "fuzz", ("a",))


async def test_purging_a_workspace_forgets_its_reported_keys_and_keeps_anothers(
    state: Path, tmp_path: Path
) -> None:
    store = await SqliteStore.open(state)
    try:
        first, second = [await registered(store, tmp_path / name) for name in ("w1", "w2")]
        for workspace_id in (first, second):
            await store.mark_findings_reported(workspace_id, "fuzz", ("a",), AT)

        await purge_workspace(store, first)

        assert await store.list_reported_findings(first, "fuzz") == frozenset()
        assert await store.list_reported_findings(second, "fuzz") == {"a"}
    finally:
        await store.close()
