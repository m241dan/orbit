"""The batches the SQLite store keeps: across reopening, a newer orbit's fields dropped, a
corrupt record skipped in the list, so a connection is still greeted with the others, but refused
when loaded, and an unreadable store or a failed write refused naming the database."""

import json
import logging
from pathlib import Path

import pytest

from orbit.agent.api import ControlPlane
from orbit.agent.application.control_plane import PlaneParts
from orbit.agent.application.ports import ReadFailed, StorageFailed
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.protocol import Catalog
from tests.agent_fakes import HELLO
from tests.batch_fakes import progress, summary
from tests.connection_helpers import say, taken
from tests.plane_fakes import FakeSource, payloads, workspace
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


async def test_a_corrupt_record_is_left_out_of_the_list_and_logged(
    store: SqliteStore, state: Path, caplog: pytest.LogCaptureFixture
) -> None:
    await store.save_batch(BATCH)
    with database(state) as connection:
        connection.execute("INSERT INTO batches (name, record) VALUES ('bad', '{oops')")
    later = summary("later", progress("/code/three"))
    await store.save_batch(later)

    with caplog.at_level(logging.WARNING):
        listed = await store.list_batches()

    assert listed == [BATCH, later]
    assert "the batch bad isn't a valid record" in caplog.text


async def test_a_connection_is_greeted_with_the_batches_beside_a_corrupt_one(
    store: SqliteStore, state: Path
) -> None:
    with database(state) as connection:
        connection.execute("INSERT INTO batches (name, record) VALUES ('bad', '{oops')")
    await store.save_batch(BATCH)
    plane = ControlPlane([workspace("a")], workspaces=FakeSource(), parts=PlaneParts(batches=store))
    greeted = plane.connect()

    await say(greeted, "hello", HELLO)
    catalog = payloads(taken(greeted))[-1]
    await plane.close()

    assert isinstance(catalog, Catalog)
    assert catalog.batches == (BATCH,)


async def test_a_corrupt_record_is_refused_as_unreadable_when_loaded(
    store: SqliteStore, state: Path
) -> None:
    with database(state) as connection:
        connection.execute("INSERT INTO batches (name, record) VALUES ('bad', '{oops')")
    with pytest.raises(ReadFailed, match=r"Couldn't read the batch bad from .*orbit\.db"):
        await store.load_batch("bad")


async def test_batches_that_cant_be_read_are_refused_as_a_failed_read(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.close()
    with pytest.raises(ReadFailed, match="Couldn't list the batches in"):
        await store.list_batches()


async def test_a_batch_that_cant_be_saved_is_refused_as_a_failed_write(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.close()
    with pytest.raises(StorageFailed, match="Couldn't save the batch bug-sweep to"):
        await store.save_batch(BATCH)
