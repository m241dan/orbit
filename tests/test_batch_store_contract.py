"""The rules every batch store keeps, checked on the fake the other tests use and on the real
SQLite store alike, so that tests built on the fake hold for the real one."""

import functools
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from orbit.agent.application.ports import BatchStore, ReadFailed
from orbit.agent.domain.batches import put_batch
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.protocol.batches import BatchSummary
from tests.batch_fakes import FakeBatchStore, progress, summary


@pytest.fixture(params=["fake", "sqlite"])
async def batch_store(request: pytest.FixtureRequest, state: Path) -> AsyncIterator[BatchStore]:
    """Each store in turn: the fake, and a real one over a database in ``state``."""
    if request.param == "fake":
        yield FakeBatchStore()
        return
    store = await SqliteStore.open(state)
    yield store
    await store.close()


@pytest.fixture(params=["fake", "sqlite"])
async def unreadable_store(request: pytest.FixtureRequest, state: Path) -> BatchStore:
    """Each store in turn that can't be read: the fake listing fails in, and a closed real
    one."""
    if request.param == "fake":
        return FakeBatchStore(list_fails=True)
    store = await SqliteStore.open(state)
    await store.close()
    return store


async def test_a_store_that_cant_be_read_refuses_the_list_as_a_failed_read(
    unreadable_store: BatchStore,
) -> None:
    with pytest.raises(ReadFailed):
        await unreadable_store.list_batches()


async def test_a_new_store_keeps_no_batches(batch_store: BatchStore) -> None:
    assert await batch_store.list_batches() == []
    assert await batch_store.load_batch("bug-sweep") is None


async def test_a_saved_batch_is_loaded_by_its_name(batch_store: BatchStore) -> None:
    batch = summary("bug-sweep", progress("/code/one"), progress("/code/two", "failed", "gone"))
    await batch_store.save_batch(batch)
    assert await batch_store.load_batch("bug-sweep") == batch


async def test_batches_list_in_the_order_they_were_first_saved(batch_store: BatchStore) -> None:
    later, earlier = summary("b", progress("/code/one")), summary("a", progress("/code/two"))
    await batch_store.save_batch(later)
    await batch_store.save_batch(earlier)
    assert await batch_store.list_batches() == [later, earlier]


async def test_a_batch_saved_again_is_replaced_in_its_place(batch_store: BatchStore) -> None:
    first, second = summary("a", progress("/code/one")), summary("b", progress("/code/two"))
    await batch_store.save_batch(first)
    await batch_store.save_batch(second)
    stopped = first.model_copy(update={"state": "stopped"})
    await batch_store.save_batch(stopped)
    assert await batch_store.list_batches() == [stopped, second]


async def test_a_store_lists_its_batches_as_put_batch_puts_them(batch_store: BatchStore) -> None:
    first, second = summary("a", progress("/code/one")), summary("b", progress("/code/two"))
    saves = (first, second, first.model_copy(update={"state": "stopped"}))
    for batch in saves:
        await batch_store.save_batch(batch)
    none: tuple[BatchSummary, ...] = ()
    put = functools.reduce(put_batch, saves, none)
    assert tuple(await batch_store.list_batches()) == put


async def test_a_deleted_batch_is_gone_and_the_others_keep_their_order(
    batch_store: BatchStore,
) -> None:
    first, second, third = (summary(name, progress(f"/code/{name}")) for name in "abc")
    for batch in (first, second, third):
        await batch_store.save_batch(batch)
    await batch_store.delete_batch("b")
    await batch_store.delete_batch("nope")
    assert await batch_store.list_batches() == [first, third]
    assert await batch_store.load_batch("b") is None
