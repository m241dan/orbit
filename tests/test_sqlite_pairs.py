"""Pairs of tasks, their contracts' versions and their peer messages, as the SQLite store keeps
them, and deleted with a workspace either side of a pair is in."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, StorageFailed
from orbit.agent.domain.pairs import (
    Contract,
    IntegrationService,
    IntegrationStep,
    PeerMessage,
    TaskPair,
    TaskRef,
)
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from tests.store_views import database

PROVIDER = TaskRef("api", "s1", "t1")
CONSUMER = TaskRef("client", "s1", "t7")
SENT_AT = datetime(2026, 12, 18, 9, 30, tzinfo=UTC)


def make_pair(
    pair_id: str, provider: TaskRef, consumer: TaskRef, owner: str | None = None
) -> TaskPair:
    """A working pair ``pair_id`` of ``provider`` and ``consumer``, owned by the workspace
    ``owner``, or the provider's if none is given, with the contract ``c-<pair_id>``."""
    return TaskPair(
        id=pair_id,
        owner_workspace_id=provider.workspace_id if owner is None else owner,
        provider=provider,
        consumer=consumer,
        contract_id=f"c-{pair_id}",
        state="working",
        messages_used=2,
        revisions_used=1,
    )


async def find_pairs(store: SqliteStore, workspace_id: str) -> list[TaskPair]:
    """The pairs of the workspace ``workspace_id`` in ``store``, in any state, in the order
    first saved."""
    return [each.pair for each in await store.find_versioned_pairs_of_workspace(workspace_id)]


def make_contract(pair_id: str, version: int) -> Contract:
    """The ``version`` of the pair ``pair_id``'s contract, with every part set."""
    return Contract(
        id=f"c-{pair_id}",
        pair_id=pair_id,
        version=version,
        text=f"Version {version}: GET /items returns the items.",
        files={"api/openapi.yaml": "openapi: 3.1.0\n", "README.md": "é\n"},
        services=(
            IntegrationService("api", ("uv", "run", "serve"), 8000, "http://localhost:8000/health"),
        ),
        steps=(IntegrationStep("client", ("npm", "test"), {"API": "http://localhost:8000"}),),
    )


def make_message(message_id: str, pair_id: str, to_task: TaskRef) -> PeerMessage:
    """The mail ``message_id`` of the pair ``pair_id`` to ``to_task`` from the other side, sent
    at :data:`SENT_AT`."""
    from_task = PROVIDER if to_task == CONSUMER else CONSUMER
    text = f"Message {message_id}"
    return PeerMessage(message_id, pair_id, from_task, to_task, "mail", text, SENT_AT)


async def test_a_pair_saved_is_loaded_whole_after_reopening(state: Path) -> None:
    store = await SqliteStore.open(state)
    pair = make_pair("p1", PROVIDER, CONSUMER)
    assert await store.load_pair("p1") is None
    await store.save_pair(pair)
    await store.close()
    reopened = await SqliteStore.open(state)
    try:
        assert await reopened.load_pair("p1") == pair
    finally:
        await reopened.close()


async def test_a_pair_saved_again_replaces_the_one_saved(store: SqliteStore) -> None:
    pair = make_pair("p1", PROVIDER, CONSUMER)
    await store.save_pair(pair)
    escalated = replace(pair, state="escalated", messages_used=9, revisions_used=2)
    await store.save_pair(escalated)
    assert await store.load_pair("p1") == escalated


async def test_pairs_are_found_by_either_sides_workspace_in_the_order_saved(
    store: SqliteStore,
) -> None:
    first = make_pair("p1", PROVIDER, CONSUMER)
    second = make_pair("p2", TaskRef("client", "s1", "t8"), TaskRef("web", "s1", "t2"))
    await store.save_pair(first)
    await store.save_pair(second)
    assert await find_pairs(store, "api") == [first]
    assert await find_pairs(store, "client") == [first, second]
    assert await find_pairs(store, "web") == [second]
    assert await find_pairs(store, "elsewhere") == []


async def test_a_pair_saved_again_keeps_its_place_in_the_order_first_saved(
    store: SqliteStore,
) -> None:
    first = make_pair("p1", PROVIDER, CONSUMER)
    second = make_pair("p2", TaskRef("api", "s1", "t2"), TaskRef("web", "s1", "t2"))
    await store.save_pair(first)
    await store.save_pair(second)
    resaved = replace(first, state="landing", messages_used=5)
    await store.save_pair(resaved)
    assert await find_pairs(store, "api") == [resaved, second]


async def test_pairs_are_found_by_the_workspace_that_owns_them_though_neither_side(
    store: SqliteStore,
) -> None:
    owned = make_pair("p1", PROVIDER, CONSUMER, owner="planning")
    by_consumer = make_pair(
        "p2", TaskRef("api", "s1", "t2"), TaskRef("web", "s1", "t2"), owner="web"
    )
    await store.save_pair(owned)
    await store.save_pair(by_consumer)
    assert await find_pairs(store, "planning") == [owned]
    assert await find_pairs(store, "api") == [owned, by_consumer]


async def test_a_task_in_two_pairs_finds_the_first_created_however_they_are_saved_again(
    store: SqliteStore,
) -> None:
    first = make_pair("p1", PROVIDER, CONSUMER)
    second = make_pair("p2", PROVIDER, TaskRef("web", "s1", "t2"))
    await store.save_pair(first)
    await store.save_pair(second)
    first_resaved = replace(first, state="landing")
    await store.save_pair(first_resaved)
    assert await store.find_pair_of_task(PROVIDER) == first_resaved
    await store.save_pair(replace(second, state="landing"))
    assert await store.find_pair_of_task(PROVIDER) == first_resaved


async def test_a_pair_is_found_by_either_of_its_tasks(store: SqliteStore) -> None:
    pair = make_pair("p1", PROVIDER, CONSUMER)
    await store.save_pair(pair)
    assert await store.find_pair_of_task(PROVIDER) == pair
    assert await store.find_pair_of_task(CONSUMER) == pair
    assert await store.find_pair_of_task(TaskRef("api", "s1", "t7")) is None


async def test_a_task_of_another_session_with_a_sides_id_finds_no_pair(store: SqliteStore) -> None:
    await store.save_pair(make_pair("p1", PROVIDER, CONSUMER))
    assert await store.find_pair_of_task(replace(PROVIDER, session_id="s2")) is None
    assert await store.find_pair_of_task(replace(CONSUMER, session_id="s2")) is None


async def test_each_version_of_a_contract_is_kept_apart(store: SqliteStore) -> None:
    await store.save_contract(make_contract("p1", 1))
    await store.save_contract(make_contract("p1", 2))
    assert await store.load_contract("c-p1", 1) == make_contract("p1", 1)
    assert await store.load_contract("c-p1", 2) == make_contract("p1", 2)
    assert await store.load_contract("c-p1", 3) is None


async def test_the_latest_version_of_a_contract_is_its_highest(store: SqliteStore) -> None:
    assert await store.load_latest_contract("c-p1") is None
    await store.save_contract(make_contract("p1", 2))
    await store.save_contract(make_contract("p1", 1))
    assert await store.load_latest_contract("c-p1") == make_contract("p1", 2)


async def test_unread_messages_list_in_order_until_marked_read(store: SqliteStore) -> None:
    for message in (
        make_message("m1", "p1", CONSUMER),
        make_message("m2", "p1", PROVIDER),
        make_message("m3", "p1", CONSUMER),
    ):
        await store.add_peer_message(message)
    assert await store.list_unread_messages(CONSUMER) == [
        make_message("m1", "p1", CONSUMER),
        make_message("m3", "p1", CONSUMER),
    ]
    await store.mark_messages_read(["m1", "gone"])
    assert await store.list_unread_messages(CONSUMER) == [make_message("m3", "p1", CONSUMER)]
    assert await store.list_unread_messages(PROVIDER) == [make_message("m2", "p1", PROVIDER)]
    assert await store.list_unread_messages(replace(PROVIDER, session_id="s2")) == []


async def test_unread_messages_count_only_those_to_the_task_not_yet_read(
    store: SqliteStore,
) -> None:
    for message in (
        make_message("m1", "p1", CONSUMER),
        make_message("m2", "p1", PROVIDER),
        make_message("m3", "p1", CONSUMER),
        make_message("m4", "p1", replace(CONSUMER, task_id="t9")),
    ):
        await store.add_peer_message(message)
    await store.mark_messages_read(["m1"])
    assert await store.count_unread_messages(CONSUMER) == 1
    assert await store.count_unread_messages(PROVIDER) == 1
    assert await store.count_unread_messages(replace(PROVIDER, session_id="s2")) == 0


async def test_purging_one_sides_workspace_deletes_its_pairs_and_leaves_another(
    store: SqliteStore, tmp_path: Path
) -> None:
    registry = WorkspaceRegistry(store)
    ids = {}
    for name in ("api", "client", "web", "admin"):
        (tmp_path / name).mkdir()
        ids[name] = (await registry.find_or_register(str(tmp_path / name))).workspace_id
    purged = make_pair("p1", TaskRef(ids["api"], "s1", "t1"), TaskRef(ids["client"], "s1", "t7"))
    kept = make_pair("p2", TaskRef(ids["web"], "s1", "t2"), TaskRef(ids["admin"], "s1", "t3"))
    for pair in (purged, kept):
        await store.save_pair(pair)
        await store.save_contract(make_contract(pair.id, 1))
        await store.add_peer_message(make_message(f"m-{pair.id}", pair.id, pair.consumer))

    await registry.purge(ids["client"])

    assert await store.load_pair("p1") is None
    assert await store.load_contract("c-p1", 1) is None
    assert await store.list_unread_messages(purged.consumer) == []
    assert await store.load_pair("p2") == kept
    assert await store.load_contract("c-p2", 1) == make_contract("p2", 1)
    assert await store.list_unread_messages(kept.consumer) == [
        make_message("m-p2", "p2", kept.consumer)
    ]


async def test_purging_a_workspace_deletes_the_pairs_it_owns_or_provides_for_another_owner(
    store: SqliteStore, tmp_path: Path
) -> None:
    registry = WorkspaceRegistry(store)
    ids = {}
    for name in ("api", "client", "planning", "web"):
        (tmp_path / name).mkdir()
        ids[name] = (await registry.find_or_register(str(tmp_path / name))).workspace_id
    by_consumer = make_pair(
        "p1",
        TaskRef(ids["api"], "s1", "t1"),
        TaskRef(ids["client"], "s1", "t7"),
        owner=ids["client"],
    )
    by_third = make_pair(
        "p2",
        TaskRef(ids["web"], "s1", "t2"),
        TaskRef(ids["client"], "s1", "t8"),
        owner=ids["planning"],
    )
    for pair in (by_consumer, by_third):
        await store.save_pair(pair)
        await store.save_contract(make_contract(pair.id, 1))
        await store.add_peer_message(make_message(f"m-{pair.id}", pair.id, pair.consumer))
    assert await find_pairs(store, ids["api"]) == [by_consumer]

    await registry.purge(ids["api"])
    await registry.purge(ids["planning"])

    for pair in (by_consumer, by_third):
        assert await store.load_pair(pair.id) is None
        assert await store.load_contract(f"c-{pair.id}", 1) is None
        assert await store.list_unread_messages(pair.consumer) == []


def read_pair(store: SqliteStore) -> Awaitable[object]:
    """Read the pair ``p1`` from ``store``."""
    return store.load_pair("p1")


def read_contract(store: SqliteStore) -> Awaitable[object]:
    """Read the first version of the contract ``c-p1`` from ``store``."""
    return store.load_contract("c-p1", 1)


def read_messages(store: SqliteStore) -> Awaitable[object]:
    """Read the messages to ``CONSUMER`` from ``store``."""
    return store.list_unread_messages(CONSUMER)


@dataclass(frozen=True)
class Corruption:
    """A ``value`` written over ``column`` of ``table``, which ``read`` then fails on, naming
    the record ``named``."""

    table: str
    column: str
    value: str
    read: Callable[[SqliteStore], Awaitable[object]]
    named: str


@pytest.mark.parametrize(
    "corruption",
    [
        Corruption("task_pairs", "state", "gone", read_pair, "the pair p1"),
        Corruption("contracts", "files", "{oops", read_contract, "the contract c-p1 version 1"),
        Corruption(
            "contracts",
            "steps",
            '[{"workspace_id": 1}]',
            read_contract,
            "the contract c-p1 version 1",
        ),
        Corruption("peer_messages", "kind", "shout", read_messages, "the peer message m1"),
    ],
)
async def test_a_row_that_isnt_a_valid_record_fails_to_read(
    store: SqliteStore, state: Path, corruption: Corruption
) -> None:
    await store.save_pair(make_pair("p1", PROVIDER, CONSUMER))
    await store.save_contract(make_contract("p1", 1))
    await store.add_peer_message(make_message("m1", "p1", CONSUMER))
    with database(state) as connection:
        connection.execute(
            f"UPDATE {corruption.table} SET {corruption.column} = ?", (corruption.value,)
        )
    with pytest.raises(ReadFailed, match=corruption.named):
        await corruption.read(store)


async def test_a_pair_saved_once_the_store_is_closed_fails_as_storage(
    store: SqliteStore,
) -> None:
    await store.close()
    with pytest.raises(StorageFailed, match="Couldn't save the pair p1 to"):
        await store.save_pair(make_pair("p1", PROVIDER, CONSUMER))
    with pytest.raises(ReadFailed, match="Couldn't find the pairs of the workspace api in"):
        await store.find_pairs_of_workspace("api", frozenset({"working"}))


async def test_mail_whose_pair_fails_to_save_is_not_kept_and_fails_as_storage(
    store: SqliteStore, state: Path
) -> None:
    pair = make_pair("p1", PROVIDER, CONSUMER)
    await store.save_pair(pair)
    with database(state) as connection:
        connection.execute(
            "CREATE TRIGGER refuse BEFORE UPDATE ON task_pairs BEGIN SELECT RAISE(ABORT, 'no'); END"
        )
    counted = replace(pair, messages_used=3)

    with pytest.raises(StorageFailed, match="Couldn't save the peer message m1 and its pair p1"):
        await store.add_counted_message(make_message("m1", "p1", CONSUMER), counted)

    assert await store.list_unread_messages(CONSUMER) == []
    assert await store.load_pair("p1") == pair


async def test_a_version_whose_pair_fails_to_save_is_not_kept_and_fails_as_storage(
    store: SqliteStore, state: Path
) -> None:
    pair = make_pair("p1", PROVIDER, CONSUMER)
    await store.save_pair(pair)
    await store.save_contract(make_contract("p1", 1))
    with database(state) as connection:
        connection.execute(
            "CREATE TRIGGER refuse BEFORE UPDATE ON task_pairs BEGIN SELECT RAISE(ABORT, 'no'); END"
        )
    counted = replace(pair, revisions_used=2)

    with pytest.raises(
        StorageFailed, match="Couldn't save the contract c-p1 version 2 and its pair p1"
    ):
        await store.save_counted_contract(make_contract("p1", 2), counted)

    assert await store.load_latest_contract("c-p1") == make_contract("p1", 1)
    assert await store.load_pair("p1") == pair
