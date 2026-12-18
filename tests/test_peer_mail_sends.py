"""``TaskPairs`` sending peer mail over sides made by hand: a message kept with its count in one
write, so a store that fails keeps and tells neither, and two sides sending at once both
counted."""

import asyncio
from datetime import UTC, datetime
from itertools import count

import pytest

from orbit.agent.application.ports import StorageFailed
from orbit.agent.application.task_pairs import TaskPairs
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import Pairing
from tests.loop_quiet import quiet_within
from tests.pair_fakes import FakePairStore, GatedPairStore, failing_storage
from tests.pair_hands import HandSide, Served
from tests.waiting import eventually

API = TaskRef("api", "s1", "3")
CLIENT = TaskRef("client", "s1", "1")
PAIR = TaskPair("p1", "api", API, CLIENT, "c1", "working", 0, 0)
V1 = Contract("c1", "p1", 1, "GET /items returns a list.", {}, (), ())
NOW = datetime(2026, 12, 18, tzinfo=UTC)


async def serving(store: FakePairStore) -> tuple[TaskPairs, Served]:
    """``api`` and ``client`` served by hand, with ``store`` keeping :data:`PAIR` and its
    contract's first version, each message given an id of its own."""
    await store.save_pair(PAIR)
    await store.save_contract(V1)
    served = Served(HandSide("api"), HandSide("client"))
    ids = count(1)
    return TaskPairs(store, served.find, lambda: f"m{next(ids)}", lambda: NOW), served


async def test_mail_the_store_fails_to_keep_with_its_count_is_neither_kept_nor_told() -> None:
    store = FakePairStore()
    pairs, served = await serving(store)
    store.counted_failure = failing_storage()

    with pytest.raises(StorageFailed):
        await pairs.send_mail(Pairing(PAIR, CLIENT, "consumer", V1), "Ready.")

    assert store.messages == []
    assert store.pairs["p1"].messages_used == 0
    assert served.sides["api"].events == []
    assert served.sides["client"].events == []


async def test_two_sides_sending_at_once_both_count_and_both_are_kept() -> None:
    store = GatedPairStore()
    pairs, _ = await serving(store)

    sends = [
        asyncio.create_task(pairs.send_mail(Pairing(PAIR, API, "provider", V1), "From api.")),
        asyncio.create_task(pairs.send_mail(Pairing(PAIR, CLIENT, "consumer", V1), "From client.")),
    ]
    await eventually(lambda: store.waiting >= 1, poll=0)
    # The second send runs as far as it can: to the lock, or without it to the gate.
    assert await quiet_within(1)
    store.gate.set()
    async with asyncio.timeout(5):
        await asyncio.gather(*sends)

    assert store.pairs["p1"].messages_used == 2
    assert sorted(message.text for message, _ in store.messages) == ["From api.", "From client."]
