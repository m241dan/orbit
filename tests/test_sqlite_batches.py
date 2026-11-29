"""The batches the SQLite store keeps: across reopening, a newer orbit's fields dropped, and a
corrupt record or a failed write refused naming the database."""

import json
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, StorageFailed
from orbit.agent.external.sqlite_store import SqliteStore
from tests.batch_fakes import progress, summary
from tests.store_views import database

BATCH = summary("bug-sweep", progress("/code/one"), progress("/code/two"))


async def test_batches_are_kept_across_reopening_the_store(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.save_batch(BATCH)
    await store.close()

    reopened = await SqliteStore.open(state)
    try:
        assert await reopened.list_batches() == [BATCH]
    finally:
        await reopened.close()


async def test_a_record_with_a_newer_orbits_fields_is_read_without_them(
    store: SqliteStore, state: Path
) -> None:
    newer = {**json.loads(BATCH.model_dump_json()), "paused_until": "tomorrow"}
    with database(state) as connection:
        connection.execute(
            "INSERT INTO batches (name, record) VALUES (?, ?)", (BATCH.name, json.dumps(newer))
        )
    assert await store.load_batch(BATCH.name) == BATCH


async def test_a_corrupt_record_is_refused_as_unreadable_naming_the_batch(
    store: SqliteStore, state: Path
) -> None:
    with database(state) as connection:
        connection.execute("INSERT INTO batches (name, record) VALUES ('bad', '{oops')")
    with pytest.raises(
        ReadFailed, match=r"Couldn't list the batches in .*orbit\.db: the batch bad"
    ):
        await store.list_batches()


async def test_a_batch_that_cant_be_saved_is_refused_as_a_failed_write(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.close()
    with pytest.raises(StorageFailed, match="Couldn't save the batch bug-sweep to"):
        await store.save_batch(BATCH)
