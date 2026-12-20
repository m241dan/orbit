"""The SQLite schema: creating, migrating and opening the database, and its transactions."""

import asyncio
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.domain.pairs import TaskPair, TaskRef
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount
from orbit.agent.external import sqlite_log, sqlite_pairs, sqlite_schema
from orbit.agent.external.sqlite_schema import MIGRATIONS, StoreError, transaction
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import register
from tests.batch_fakes import progress, summary
from tests.store_views import Opener, database, open_view, store_threads
from tests.waiting import eventually

# Failures at open

BATCH = summary("bug-sweep", progress("/code/one"))

NEWER = rf"orbit\.db has schema version 99, newer than .* {len(MIGRATIONS)};"


async def test_a_newer_database_is_refused_naming_both_versions(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    await (await open_store(workspace)).close()
    with database(state) as connection:
        connection.execute("INSERT INTO schema_version (version) VALUES (99)")
    with pytest.raises(StoreError, match=NEWER):
        await open_store(workspace)
    assert store_threads() == []


def racing(
    monkeypatch: pytest.MonkeyPatch, state: Path, meanwhile: Callable[[sqlite3.Connection], object]
) -> None:
    """Makes another connection run ``meanwhile`` once the store has read its schema version."""
    read = sqlite_schema._schema_version

    def read_then_race(connection: sqlite3.Connection) -> int:
        version = read(connection)
        with database(state) as other:
            meanwhile(other)
        return version

    monkeypatch.setattr(sqlite_schema, "_schema_version", read_then_race)


async def test_a_migration_applied_meanwhile_by_another_orbit_isnt_run_again(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    racing(monkeypatch, state, lambda other: sqlite_schema._apply(other, 1, state / "orbit.db"))
    await open_store(workspace)
    with database(state) as connection:
        assert connection.execute("SELECT version FROM schema_version").fetchall() == [
            (version,) for version in range(1, len(MIGRATIONS) + 1)
        ]


async def test_a_newer_version_written_meanwhile_is_refused(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    def newer(other: sqlite3.Connection) -> None:
        other.execute("INSERT INTO schema_version (version) VALUES (99)")

    racing(monkeypatch, state, newer)
    with pytest.raises(StoreError, match=NEWER):
        await open_store(workspace)
    with database(state) as connection:
        tables = connection.execute("SELECT name FROM sqlite_master WHERE name = 'workspaces'")
        assert tables.fetchall() == []


async def test_stores_opened_at_once_on_a_new_state_directory_both_open(
    open_store: Opener, state: Path, tmp_path: Path
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    await asyncio.gather(open_store(first), open_store(second))
    with database(state) as connection:
        assert connection.execute("SELECT version FROM schema_version").fetchall() == [
            (version,) for version in range(1, len(MIGRATIONS) + 1)
        ]
        assert connection.execute("SELECT count(*) FROM workspaces").fetchone() == (2,)


async def test_a_file_that_isnt_a_database_is_refused_naming_it(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    state.mkdir(parents=True)
    (state / "orbit.db").write_bytes(b"not a database at all, " * 100)
    with pytest.raises(StoreError, match=r"Couldn't open the database .*orbit\.db: "):
        await open_store(workspace)


async def test_a_database_that_cant_be_created_is_refused(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    state.write_text("in the way")
    with pytest.raises(StoreError, match=r"Couldn't create the database .*orbit\.db: "):
        await open_store(workspace)


async def test_a_database_that_cant_be_connected_to_is_refused(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, workspace: Path
) -> None:
    def refused(*args: object, **kwargs: object) -> sqlite3.Connection:
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(sqlite3, "connect", refused)
    with pytest.raises(StoreError, match=r"Couldn't open the database .*: unable to open"):
        await open_store(workspace)


async def test_a_failed_migration_is_rolled_back_and_refused(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    await (await open_store(workspace)).close()
    broken = (*MIGRATIONS, ("CREATE TABLE extra (x)", "NOT SQL"))
    monkeypatch.setattr(sqlite_schema, "MIGRATIONS", broken)
    upgrade = rf"upgrade the database .*orbit\.db to schema version {len(MIGRATIONS) + 1}"
    with pytest.raises(StoreError, match=upgrade):
        await open_store(workspace)
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        tables = connection.execute("SELECT name FROM sqlite_master WHERE name = 'extra'")
        assert tables.fetchall() == []


def locked_new_database(state: Path) -> sqlite3.Connection:
    """Another connection to a new, empty database in ``state``, not yet in WAL mode, holding
    its write lock."""
    state.mkdir(parents=True)
    connection = sqlite3.connect(state / "orbit.db", isolation_level=None)
    connection.execute("CREATE TABLE held (x)")
    connection.execute("BEGIN IMMEDIATE")
    return connection


class Retries:
    """Stands in for the schema module's ``time``, counting the waits before trying again."""

    def __init__(self) -> None:
        self.waits = 0
        self.monotonic = time.monotonic

    def sleep(self, seconds: float) -> None:
        self.waits += 1
        time.sleep(seconds)


async def test_a_switch_to_wal_mode_refused_at_once_is_tried_until_it_works(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    retries = Retries()
    monkeypatch.setattr(sqlite_schema, "time", retries)
    with closing(locked_new_database(state)) as connection:
        opening = asyncio.ensure_future(open_store(workspace))
        await eventually(lambda: retries.waits >= 2)
        assert not opening.done()
        connection.execute("ROLLBACK")
        await opening
    with database(state) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)


async def test_a_switch_to_wal_mode_refused_for_too_long_is_refused(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    monkeypatch.setattr(sqlite_schema, "BUSY_TIMEOUT", 0.05)
    refused = pytest.raises(StoreError, match=r"Couldn't open the database .*: database is locked")
    with closing(locked_new_database(state)), refused:
        await open_store(workspace)


async def test_a_migration_that_cant_start_is_refused(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    state.mkdir(parents=True)
    with database(state) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        connection.execute("BEGIN IMMEDIATE")  # Another writer holds the database.
        monkeypatch.setattr(sqlite_schema, "BUSY_TIMEOUT", 0.05)
        with pytest.raises(StoreError, match=r"to schema version 1: database is locked"):
            await open_store(workspace)


async def test_a_store_that_fails_to_open_closes_its_connection(
    monkeypatch: pytest.MonkeyPatch, state: Path
) -> None:
    def fail(connection: sqlite3.Connection, database: Path) -> None:
        raise RuntimeError("migration broke")

    monkeypatch.setattr(sqlite_schema, "_migrate", fail)
    with pytest.raises(RuntimeError, match="migration broke"):
        await SqliteStore.open(state)
    assert store_threads() == []


async def test_a_version_4_database_upgrades_with_no_workspace_served(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:4])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, workspace.resolve(), None)
        connection.close()
    store = await SqliteStore.open(state)
    await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT path, served FROM workspaces").fetchall() == [
            (str(workspace), 0)
        ]


async def test_a_version_5_database_upgrades_to_6_with_no_workspace_managed(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:5])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, workspace.resolve(), None)
        connection.close()
    store = await SqliteStore.open(state)
    await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT path, managed FROM workspaces").fetchall() == [
            (str(workspace), 0)
        ]


async def test_a_version_6_database_upgrades_to_7_with_no_usage_recorded(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:6])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, workspace.resolve(), None)
        connection.close()
    store = await SqliteStore.open(state)
    await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT count(*) FROM usage").fetchone() == (0,)
        assert connection.execute("SELECT path FROM workspaces").fetchall() == [(str(workspace),)]


async def test_a_version_7_database_upgrades_to_8_stamping_the_served_workspaces(
    monkeypatch: pytest.MonkeyPatch, state: Path, tmp_path: Path
) -> None:
    served, other = tmp_path.resolve() / "served", tmp_path.resolve() / "other"
    served.mkdir()
    other.mkdir()
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:7])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, served, None)
        register(connection, other, None)
        connection.execute("UPDATE workspaces SET served = 1 WHERE path = ?", (str(served),))
        connection.close()
    before = datetime.now(UTC)
    store = await SqliteStore.open(state)
    await store.close()
    after = datetime.now(UTC)
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        rows = dict(connection.execute("SELECT path, added_at FROM workspaces").fetchall())
    assert rows[str(other)] is None
    # The migration's time is to the millisecond.
    assert (
        before.replace(microsecond=before.microsecond // 1000 * 1000)
        <= datetime.fromisoformat(rows[str(served)])
        <= after
    )


async def test_a_version_8_database_upgrades_to_9_with_no_record_moved(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:8])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, workspace.resolve(), None)
        connection.close()
    store = await SqliteStore.open(state)
    await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT count(*) FROM record_moves").fetchone() == (0,)


async def test_a_version_9_database_upgrades_to_10_with_no_credits_spent_by_its_turns(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:9])
        connection = sqlite_schema.open_database(state / "orbit.db")
        workspace_id = register(connection, workspace.resolve(), None).workspace_id
        connection.execute(
            "INSERT INTO usage VALUES (?, 's', 'coder', NULL, 1, 2, 3, 4, 0.5, 'then')",
            (workspace_id,),
        )
        connection.close()
    store = await SqliteStore.open(state)
    await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT cost_usd, credits FROM usage").fetchall() == [(0.5, 0)]


async def test_a_version_10_database_upgrades_with_no_reports(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:10])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, workspace.resolve(), None)
        connection.close()
    store = await SqliteStore.open(state)
    await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT count(*) FROM reports").fetchone() == (0,)


async def test_a_version_13_database_upgrades_its_review_counts_with_no_sample_record(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:13])
        connection = sqlite_schema.open_database(state / "orbit.db")
        workspace_id = register(connection, workspace.resolve(), None).workspace_id
        connection.execute("INSERT INTO reviews VALUES (?, 4, 'abc')", (workspace_id,))
        connection.close()
    view = await open_view(state, workspace)
    try:
        assert await view.review_count() == SuperReviewCount(4, "abc", 0, {})
    finally:
        await view.close()


async def test_a_version_14_database_upgrades_its_review_counts_with_no_merge_holds(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:14])
        connection = sqlite_schema.open_database(state / "orbit.db")
        workspace_id = register(connection, workspace.resolve(), None).workspace_id
        connection.execute("INSERT INTO reviews VALUES (?, 4, 'abc', 1, '{}')", (workspace_id,))
        connection.close()
    view = await open_view(state, workspace)
    try:
        assert await view.merge_holds() == ()
        assert await view.review_count() == SuperReviewCount(4, "abc", 1, {})
    finally:
        await view.close()


async def test_a_version_12_database_upgrades_its_review_counts_with_no_last_super_commit(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:12])
        connection = sqlite_schema.open_database(state / "orbit.db")
        workspace_id = register(connection, workspace.resolve(), None).workspace_id
        connection.execute("INSERT INTO reviews VALUES (?, 4)", (workspace_id,))
        connection.close()
    view = await open_view(state, workspace)
    try:
        assert await view.review_count() == SuperReviewCount(4)
    finally:
        await view.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )


# Transactions


@contextmanager
def scratch() -> Iterator[sqlite3.Connection]:
    """An in-memory database in autocommit mode, with an empty table ``t``."""
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        connection.execute("CREATE TABLE t (x)")
        yield connection


def test_a_transaction_whose_block_raises_is_rolled_back() -> None:
    with scratch() as connection:
        with pytest.raises(RuntimeError, match="broke"), transaction(connection):
            connection.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("broke")
        assert not connection.in_transaction
        assert connection.execute("SELECT count(*) FROM t").fetchone() == (0,)


def test_a_transaction_commits_inside_the_committing_context() -> None:
    seen: list[str] = []

    @contextmanager
    def committing() -> Iterator[None]:
        seen.append(f"before, in a transaction: {connection.in_transaction}")
        yield
        seen.append(f"after, in a transaction: {connection.in_transaction}")

    with scratch() as connection:
        with transaction(connection, committing):
            connection.execute("INSERT INTO t VALUES (1)")
        assert connection.execute("SELECT count(*) FROM t").fetchone() == (1,)
    assert seen == ["before, in a transaction: True", "after, in a transaction: False"]


def test_a_transaction_whose_commit_is_refused_is_rolled_back() -> None:
    @contextmanager
    def refusing() -> Iterator[None]:
        raise RuntimeError("not now")
        yield

    with scratch() as connection:
        with pytest.raises(RuntimeError, match="not now"), transaction(connection, refusing):
            connection.execute("INSERT INTO t VALUES (1)")
        assert not connection.in_transaction
        assert connection.execute("SELECT count(*) FROM t").fetchone() == (0,)


async def test_a_version_17_database_upgrades_its_review_counts_with_no_knowledge_count(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:17])
        connection = sqlite_schema.open_database(state / "orbit.db")
        workspace_id = register(connection, workspace.resolve(), None).workspace_id
        connection.execute(
            "INSERT INTO reviews VALUES (?, 4, 'abc', 1, '{}', '[]', '{}')", (workspace_id,)
        )
        connection.close()
    view = await open_view(state, workspace)
    try:
        assert await view.review_count() == SuperReviewCount(4, "abc", 1, {}, KnowledgeCount())
    finally:
        await view.close()


async def test_a_version_18_database_upgrades_to_keep_batches(
    monkeypatch: pytest.MonkeyPatch, state: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:18])
        sqlite_schema.open_database(state / "orbit.db").close()
    store = await SqliteStore.open(state)
    try:
        await store.save_batch(BATCH)
        assert await store.list_batches() == [BATCH]
    finally:
        await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )


async def test_a_version_20_database_upgrades_to_keep_habitats_and_their_proofs(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:20])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, workspace.resolve(), None)
        connection.close()
    await (await SqliteStore.open(state)).close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT count(*) FROM habitats").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM habitat_proofs").fetchone() == (0,)


async def test_a_version_21_database_upgrades_to_keep_pairs_contracts_and_peer_messages(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:21])
        connection = sqlite_schema.open_database(state / "orbit.db")
        register(connection, workspace.resolve(), None)
        connection.close()
    await (await SqliteStore.open(state)).close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        for table in ("task_pairs", "contracts", "peer_messages"):
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        assert not {"task_pairs", "contracts", "peer_messages"} & set(
            sqlite_schema.workspace_tables(connection)
        )


def query_plan(state: Path, query: str, parameters: tuple[object, ...]) -> list[str]:
    """The details of SQLite's plan for ``query`` with ``parameters`` over the store's
    database in ``state``."""
    with database(state) as connection:
        rows = connection.execute(f"EXPLAIN QUERY PLAN {query}", parameters).fetchall()
    return [str(detail) for (*_, detail) in rows]


OLD_PAIR = TaskPair(
    id="p1",
    owner_workspace_id="w1",
    provider=TaskRef("w1", "", "t1"),
    consumer=TaskRef("w2", "", "t2"),
    contract_id="c1",
    state="working",
    messages_used=0,
    revisions_used=0,
)
UNREAD = (
    "SELECT id FROM peer_messages"
    " WHERE to_workspace_id = ? AND to_session_id = ? AND to_task_id = ? AND read = 0"
    " ORDER BY rowid"
)
UNREAD_PLAN = [
    "SEARCH peer_messages USING INDEX peer_messages_to"
    " (to_workspace_id=? AND to_session_id=? AND to_task_id=? AND read=?)"
]


async def test_a_version_22_database_upgrades_its_pairs_and_messages_to_name_no_session(
    monkeypatch: pytest.MonkeyPatch, state: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:22])
        with closing(sqlite_schema.open_database(state / "orbit.db")) as connection:
            connection.execute(
                "INSERT INTO task_pairs VALUES"
                " ('p1', 'w1', 'w1', 't1', 'w2', 't2', 'c1', 'working', 0, 0)"
            )
            connection.execute(
                "INSERT INTO peer_messages VALUES"
                " ('m1', 'p1', 'w1', 't1', 'w2', 't2', 'mail', 'hello', 0)"
            )
            connection.commit()
    store = await SqliteStore.open(state)
    try:
        assert await store.load_pair("p1") == OLD_PAIR
        assert await store.find_pair_of_task(TaskRef("w1", "s1", "t1")) is None
        assert await store.find_pair_of_task(TaskRef("w2", "s2", "t2")) is None
        assert await store.list_unread_messages(TaskRef("w2", "s2", "t2")) == []
    finally:
        await store.close()
    assert query_plan(state, UNREAD, ("w2", "s2", "t2")) == UNREAD_PLAN


ROLE_AGENTS_PLAN = [
    "SEARCH events USING INDEX events_type (workspace_id=? AND session_id=? AND type=?)"
]


async def test_a_new_database_finds_a_roles_agents_by_the_events_type_index(
    state: Path,
) -> None:
    await (await SqliteStore.open(state)).close()
    assert query_plan(state, sqlite_log._ROLE_AGENTS, ("w", "s", "coder")) == ROLE_AGENTS_PLAN


async def test_a_version_19_database_upgrades_to_find_a_roles_agents_by_the_events_type_index(
    monkeypatch: pytest.MonkeyPatch, state: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:19])
        sqlite_schema.open_database(state / "orbit.db").close()
    await (await SqliteStore.open(state)).close()
    assert query_plan(state, sqlite_log._ROLE_AGENTS, ("w", "s", "coder")) == ROLE_AGENTS_PLAN


async def test_a_new_database_finds_a_roles_first_event_by_the_events_type_index(
    state: Path,
) -> None:
    await (await SqliteStore.open(state)).close()
    parameters = ("w", "s", "coder", *sqlite_log._OF_ROLE_TYPES)
    plan = query_plan(state, sqlite_log._ROLE_FIRST, parameters)
    read = [detail for detail in plan if "events" in detail.split()]
    assert read == ROLE_AGENTS_PLAN * len(sqlite_log._ROLE_NAMING_TYPES)


async def test_a_stretch_of_the_log_is_still_read_by_seq_on_the_primary_key(state: Path) -> None:
    await (await SqliteStore.open(state)).close()
    scanned = f"SELECT seq, json {sqlite_log._SCANNED}"
    assert query_plan(state, scanned, ("w", "s", "coder", 10, 5)) == [
        "SEARCH events USING INDEX sqlite_autoindex_events_1 "
        "(workspace_id=? AND session_id=? AND seq<?)"
    ]


async def test_a_sessions_last_shown_events_are_read_by_seq_on_the_primary_key(
    state: Path,
) -> None:
    await (await SqliteStore.open(state)).close()
    parameters = ("w", "s", *sqlite_log._HIDDEN_TYPES, 5)
    assert query_plan(state, sqlite_log._RECENT, parameters) == [
        "SEARCH events USING INDEX sqlite_autoindex_events_1 (workspace_id=? AND session_id=?)"
    ]


async def test_a_page_of_shown_events_is_read_by_seq_on_the_primary_key(state: Path) -> None:
    await (await SqliteStore.open(state)).close()
    parameters = ("w", "s", 10, *sqlite_log._HIDDEN_TYPES, 5)
    assert query_plan(state, sqlite_log._SHOWN_BEFORE, parameters) == [
        "SEARCH events USING INDEX sqlite_autoindex_events_1 "
        "(workspace_id=? AND session_id=? AND seq<?)"
    ]


PAIR_INDEXES = {
    "task_pairs_provider",
    "task_pairs_consumer",
    "contracts_pair",
    "peer_messages_pair",
}
PAIR_OF_TASK = sqlite_pairs._select_pairs(sqlite_pairs._OF_TASK) + " ORDER BY rowid"
PAIR_OF_TASK_PLAN = [
    "MULTI-INDEX OR",
    "INDEX 1",
    "SEARCH task_pairs USING INDEX task_pairs_provider"
    " (provider_workspace_id=? AND provider_session_id=? AND provider_task_id=?)",
    "INDEX 2",
    "SEARCH task_pairs USING INDEX task_pairs_consumer"
    " (consumer_workspace_id=? AND consumer_session_id=? AND consumer_task_id=?)",
    "USE TEMP B-TREE FOR ORDER BY",
]


def index_names(state: Path) -> set[str]:
    """The names of the indexes created in the store's database in ``state``, leaving out
    SQLite's own."""
    with database(state) as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
        ).fetchall()
    return {str(name) for (name,) in rows}


async def test_a_version_24_database_upgrades_to_index_pair_sides_and_pair_ids(
    monkeypatch: pytest.MonkeyPatch, state: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:24])
        sqlite_schema.open_database(state / "orbit.db").close()
    assert not PAIR_INDEXES & index_names(state)
    await (await SqliteStore.open(state)).close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
    assert index_names(state) >= PAIR_INDEXES


async def test_a_new_database_finds_a_tasks_pair_by_the_side_indexes(state: Path) -> None:
    await (await SqliteStore.open(state)).close()
    with database(state) as connection:
        rows = connection.execute(
            f"EXPLAIN QUERY PLAN {PAIR_OF_TASK}", {"workspace": "w", "session": "s", "task": "t"}
        ).fetchall()
    assert [str(detail) for (*_, detail) in rows] == PAIR_OF_TASK_PLAN


async def test_deleting_a_workspaces_pairs_finds_their_contracts_and_messages_by_pair_id(
    state: Path,
) -> None:
    await (await SqliteStore.open(state)).close()
    for table, index in (("contracts", "contracts_pair"), ("peer_messages", "peer_messages_pair")):
        deleted = f"DELETE FROM {table} WHERE pair_id IN ({sqlite_pairs._OF_WORKSPACE})"
        with database(state) as connection:
            rows = connection.execute(f"EXPLAIN QUERY PLAN {deleted}", {"workspace": "w"})
            (_, _, _, first), *_ = rows.fetchall()
        assert first == f"SEARCH {table} USING COVERING INDEX {index} (pair_id=?)"


async def test_a_version_25_database_upgrades_to_index_pairs_by_owner(
    monkeypatch: pytest.MonkeyPatch, state: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:25])
        sqlite_schema.open_database(state / "orbit.db").close()
    assert "task_pairs_owner" not in index_names(state)
    await (await SqliteStore.open(state)).close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
    assert "task_pairs_owner" in index_names(state)


WORKSPACE_PAIRS_PLAN = [
    "MULTI-INDEX OR",
    "INDEX 1",
    "SEARCH task_pairs USING INDEX task_pairs_owner (owner_workspace_id=?)",
    "INDEX 2",
    "SEARCH task_pairs USING INDEX task_pairs_provider (provider_workspace_id=?)",
    "INDEX 3",
    "SEARCH task_pairs USING INDEX task_pairs_consumer (consumer_workspace_id=?)",
]


@pytest.mark.parametrize(
    "query",
    [
        sqlite_pairs._select_pairs_of_workspace(("ready",)),
        sqlite_pairs._select_pairs_of_workspace(("ready", "landing")),
        sqlite_pairs._select_versioned_pairs(),
    ],
)
async def test_a_workspaces_pairs_are_found_by_indexes_without_scanning_the_pairs(
    state: Path, query: str
) -> None:
    await (await SqliteStore.open(state)).close()
    parameters = {"workspace": "w", "state0": "ready", "state1": "landing"}
    with database(state) as connection:
        rows = connection.execute(f"EXPLAIN QUERY PLAN {query}", parameters).fetchall()
    details = [str(detail) for (*_, detail) in rows]
    assert not [detail for detail in details if detail.startswith("SCAN")]
    assert set(WORKSPACE_PAIRS_PLAN) <= set(details)


async def test_a_workspaces_pairs_versions_are_found_by_the_contracts_key(state: Path) -> None:
    await (await SqliteStore.open(state)).close()
    with database(state) as connection:
        rows = connection.execute(
            f"EXPLAIN QUERY PLAN {sqlite_pairs._select_versioned_pairs()}", {"workspace": "w"}
        ).fetchall()
    assert "SEARCH contracts USING COVERING INDEX sqlite_autoindex_contracts_1 (id=?)" in [
        str(detail) for (*_, detail) in rows
    ]
