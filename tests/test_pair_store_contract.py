"""The rules every pair store keeps, checked on the fake the other tests use and on the real
SQLite store alike, so that tests built on the fake hold for the real one."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.ports import PairStore
from orbit.agent.domain.pairs import Contract, PeerMessage, TaskPair, TaskRef
from orbit.agent.external.sqlite_store import SqliteStore
from tests.pair_fakes import FakePairStore

PROVIDER = TaskRef("api", "s1", "t1")
CONSUMER = TaskRef("client", "s1", "t7")
PAIR = TaskPair("p1", "api", PROVIDER, CONSUMER, "c-p1", "working", 0, 0)
SENT_AT = datetime(2026, 12, 18, 9, 30, tzinfo=UTC)


def mail(message_id: str, to_task: TaskRef) -> PeerMessage:
    """The mail ``message_id`` of :data:`PAIR` to ``to_task`` from the other side."""
    from_task = PROVIDER if to_task == CONSUMER else CONSUMER
    return PeerMessage(message_id, "p1", from_task, to_task, "mail", message_id, SENT_AT)


def version(number: int) -> Contract:
    """The version ``number`` of :data:`PAIR`'s contract."""
    return Contract("c-p1", "p1", number, f"Version {number}.", {}, (), ())


@pytest.fixture(params=["fake", "sqlite"])
async def pair_store(request: pytest.FixtureRequest, state: Path) -> AsyncIterator[PairStore]:
    """Each store in turn: the fake, and a real one over a database in ``state``."""
    if request.param == "fake":
        yield FakePairStore()
        return
    store = await SqliteStore.open(state)
    yield store
    await store.close()


async def test_counted_mail_is_kept_unread_with_its_pair_saved(pair_store: PairStore) -> None:
    await pair_store.save_pair(PAIR)
    counted = replace(PAIR, messages_used=1)

    await pair_store.add_counted_message(mail("m1", CONSUMER), counted)

    assert await pair_store.list_unread_messages(CONSUMER) == [mail("m1", CONSUMER)]
    assert await pair_store.load_pair("p1") == counted


async def test_counted_mail_lists_after_mail_already_sent(pair_store: PairStore) -> None:
    await pair_store.save_pair(PAIR)
    await pair_store.add_peer_message(mail("m1", CONSUMER))

    await pair_store.add_counted_message(mail("m2", CONSUMER), replace(PAIR, messages_used=1))

    assert await pair_store.list_unread_messages(CONSUMER) == [
        mail("m1", CONSUMER),
        mail("m2", CONSUMER),
    ]
    assert await pair_store.find_pair_of_task(PROVIDER) == replace(PAIR, messages_used=1)


async def test_unread_mail_counts_only_unread_mail_to_the_task(pair_store: PairStore) -> None:
    await pair_store.save_pair(PAIR)
    for message in (mail("m1", CONSUMER), mail("m2", CONSUMER), mail("m3", PROVIDER)):
        await pair_store.add_peer_message(message)
    await pair_store.mark_messages_read(["m1"])

    assert await pair_store.count_unread_messages(CONSUMER) == 1
    assert await pair_store.count_unread_messages(PROVIDER) == 1
    assert await pair_store.count_unread_messages(replace(CONSUMER, task_id="t9")) == 0


async def test_a_counted_version_is_kept_with_its_pair_saved(pair_store: PairStore) -> None:
    await pair_store.save_pair(PAIR)
    await pair_store.save_contract(version(1))
    counted = replace(PAIR, revisions_used=1)

    await pair_store.save_counted_contract(version(2), counted)

    assert await pair_store.load_latest_contract("c-p1") == version(2)
    assert await pair_store.load_contract("c-p1", 1) == version(1)
    assert await pair_store.load_pair("p1") == counted
