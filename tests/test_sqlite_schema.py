import asyncio
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.domain.pairs import TaskPair, TaskRef
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount
from orbit.agent.domain.usage_totals import SpendTotals
from orbit.agent.external import sqlite_log, sqlite_pairs, sqlite_schema, sqlite_usage
from orbit.agent.external.sqlite_schema import MIGRATIONS, StoreError, transaction
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import register
from orbit.protocol import Usage
from tests.batch_fakes import progress, summary
from tests.os_errors import DENIED
from tests.store_views import Opener, database, open_view, store_threads
from tests.waiting import eventually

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


async def test_a_database_one_version_past_recipe_image_verify_steps_is_refused(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    await (await open_store(workspace)).close()
    with database(state) as connection:
        connection.execute("INSERT INTO schema_version (version) VALUES (53)")
    with pytest.raises(StoreError, match=r"schema version 53, newer than .* 52;"):
        await open_store(workspace)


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


async def test_a_database_in_a_directory_it_cant_write_names_it_once_with_the_bare_reason(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    state.mkdir()
    state.chmod(0o500)
    try:
        with pytest.raises(StoreError) as refused:
            await open_store(workspace)
    finally:
        state.chmod(0o700)
    assert str(refused.value) == f"Couldn't create the database {state / 'orbit.db'}: {DENIED}"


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
        connection.execute("BEGIN IMMEDIATE")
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


type MakeOld = Callable[[int, str | None], None]


@pytest.fixture
def make_old(monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path) -> MakeOld:
    """Leaves a database of a version with the workspace registered, and the row an insert adds
    given the workspace's id."""

    def make(version: int, insert: str | None) -> None:
        with monkeypatch.context() as patched:
            patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:version])
            with closing(sqlite_schema.open_database(state / "orbit.db")) as connection:
                workspace_id = register(connection, workspace.resolve(), None).workspace_id
                if insert is not None:
                    connection.execute(insert, (workspace_id,))

    return make


@dataclass(frozen=True)
class Upgrade:
    version: int
    query: str
    row: tuple[object, ...]
    insert: str | None = None


UPGRADES = (
    Upgrade(4, "SELECT served FROM workspaces", (0,)),
    Upgrade(5, "SELECT managed FROM workspaces", (0,)),
    Upgrade(6, "SELECT (SELECT count(*) FROM usage), count(*) FROM workspaces", (0, 1)),
    Upgrade(8, "SELECT count(*) FROM record_moves", (0,)),
    Upgrade(
        9,
        "SELECT cost_usd, credits FROM usage",
        (0.5, 0),
        insert="INSERT INTO usage VALUES (?, 's', 'coder', NULL, 1, 2, 3, 4, 0.5, 'then')",
    ),
    Upgrade(10, "SELECT count(*) FROM reports", (0,)),
    Upgrade(20, "SELECT (SELECT count(*) FROM habitats), count(*) FROM habitat_proofs", (0, 0)),
    Upgrade(
        21,
        "SELECT (SELECT count(*) FROM task_pairs), (SELECT count(*) FROM contracts),"
        " count(*) FROM peer_messages",
        (0, 0, 0),
    ),
    Upgrade(29, "SELECT count(*) FROM finding_proofs", (0,)),
    Upgrade(
        30,
        "SELECT finding, task FROM finding_proofs",
        ("F1", None),
        insert="INSERT INTO finding_proofs VALUES"
        " (?, 1, 's', 'b', 'F1', 'c', 'test', '{}', '[]', NULL, '', '', 'confirmed', 'then')",
    ),
    Upgrade(
        32,
        "SELECT finding, hidden FROM finding_proofs",
        ("F1", None),
        insert="INSERT INTO finding_proofs VALUES (?, 1, 's', 'b', 'F1', 'c', 'test', '{}', '[]',"
        " NULL, '', '', 'confirmed', 'then', NULL, NULL)",
    ),
    Upgrade(
        33,
        "SELECT last_id FROM proof_counters",
        (4,),
        insert="INSERT INTO finding_proofs VALUES (?, 4, 's', 'b', 'F1', 'c', 'test', '{}', '[]',"
        " NULL, '', '', 'confirmed', 'then', NULL, NULL, NULL)",
    ),
    Upgrade(
        35,
        "SELECT id, title, last_output, (SELECT count(*) FROM scenario_counters) FROM scenarios",
        (1, "T", None, 0),
        insert="INSERT INTO scenarios VALUES (?, 1, 's', 'T', '', '', '[]', 'planner', 'then',"
        " 'draft', 'waiting', '{}', '[]', 0, 0)",
    ),
    Upgrade(
        37,
        "SELECT id, title, status, files, writing, write_attempts, last_output FROM scenarios",
        (2, "T", "failing", '{"a.py": "x"}', "written", 3, None),
        insert="INSERT INTO scenarios VALUES (?, 2, 's', 'T', '', '', '[]', 'planner', 'then',"
        " 'approved', 'failing', '{\"a.py\": \"x\"}', '[\"pytest\"]', 1, 3, 'written')",
    ),
    Upgrade(
        38,
        "SELECT id, status, writing, last_output, question FROM scenarios",
        (3, "failing", "written", "1 failed", None),
        insert="INSERT INTO scenarios VALUES (?, 3, 's', 'T', '', '', '[]', 'planner', 'then',"
        " 'approved', 'failing', '{\"a.py\": \"x\"}', '[\"pytest\"]', 1, 3, 'written',"
        " '1 failed')",
    ),
    Upgrade(
        39,
        "SELECT id, title, status, last_output, question, last_seed FROM scenarios ORDER BY id",
        (4, "T", "failing", "1 failed", "Which?", None),
        insert="INSERT INTO scenarios VALUES (?, 4, 's', 'T', '', '', '[]', 'planner', 'then',"
        " 'approved', 'failing', '{\"a.py\": \"x\"}', '[\"pytest\"]', 1, 3, 'written',"
        " '1 failed', 'Which?')",
    ),
    Upgrade(
        40,
        "SELECT id, last_seed, (SELECT count(*) FROM background_findings) FROM scenarios",
        (5, "7", 0),
        insert="INSERT INTO scenarios VALUES (?, 5, 's', 'T', '', '', '[]', 'planner', 'then',"
        " 'approved', 'failing', '{\"a.py\": \"x\"}', '[\"pytest\"]', 1, 3, 'written',"
        " '1 failed', 'Which?', '7')",
    ),
    Upgrade(
        41,
        "SELECT id, writing, listing FROM scenarios",
        (6, "unwritten", "unlisted"),
        insert="INSERT INTO scenarios VALUES (?, 6, 's', 'T', '', '', '[]', 'planner', 'then',"
        " 'approved', 'waiting', '{}', '[]', 0, 0, 'unwritten', NULL, NULL, NULL)",
    ),
    Upgrade(
        41,
        "SELECT id, writing, write_attempts, listing FROM scenarios",
        (7, "written", 1, "unlisted"),
        insert="INSERT INTO scenarios VALUES (?, 7, 's', 'T', '', '', '[]', 'planner', 'then',"
        " 'approved', 'passing', '{\"a.py\": \"x\"}', '[\"pytest\"]', 0, 1, 'written', NULL,"
        " NULL, NULL)",
    ),
    Upgrade(
        42,
        "SELECT (SELECT count(*) FROM turn_memory), role, input_tokens, credits FROM usage",
        (0, "coder", 1, 0.5),
        insert="INSERT INTO usage VALUES (?, 's', 'coder', NULL, 1, 2, 3, 4, 0.25, 'then', 0.5)",
    ),
    Upgrade(
        43,
        "SELECT (SELECT count(*) FROM recipe_images), role, seconds, killed FROM turn_memory",
        (0, "coder", 1.5, "killed"),
        insert="INSERT INTO turn_memory VALUES"
        " (1, ?, 'coder', 'then', 1.5, NULL, 2, 3, 4, 'killed')",
    ),
    Upgrade(
        44,
        "SELECT name, base_recipe, dockerfile_path, target FROM recipe_images",
        ("recipe:a", "", None, None),
        insert="INSERT INTO recipe_images VALUES"
        " (1, ?, 'recipe:a', 'h', 's', '[]', NULL, 's1', '1', '{}')",
    ),
    Upgrade(
        51,
        "SELECT name, target, verify FROM recipe_images",
        ("recipe:a", "test", None),
        insert="INSERT INTO recipe_images VALUES"
        " (1, ?, 'recipe:a', 'h', 's', '[]', NULL, 's1', '1', '{}', '', 'Dockerfile', 'test')",
    ),
)


@pytest.mark.parametrize("upgrade", UPGRADES, ids=lambda upgrade: f"version {upgrade.version}")
async def test_an_older_database_upgrades_to_the_newest_version_keeping_its_rows(
    make_old: MakeOld, state: Path, upgrade: Upgrade
) -> None:
    make_old(upgrade.version, upgrade.insert)
    await (await SqliteStore.open(state)).close()
    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute(upgrade.query).fetchall() == [upgrade.row]


BEFORE_SCENARIOS = 34
BEFORE_SCENARIOS_WRITING = 36


async def test_a_database_before_scenarios_upgrades_keeping_its_rows_with_no_scenarios(
    make_old: MakeOld, state: Path
) -> None:
    [proof_upgrade] = [upgrade for upgrade in UPGRADES if upgrade.version == 33]
    make_old(BEFORE_SCENARIOS, proof_upgrade.insert)
    with database(state) as connection:
        connection.execute("INSERT INTO proof_counters SELECT id, 4 FROM workspaces")
        connection.execute(
            "INSERT INTO sessions (workspace_id, id, name, last_active, record)"
            " SELECT id, 's', 'kept', 'then', '{}' FROM workspaces"
        )

    await (await SqliteStore.open(state)).close()

    with database(state) as connection:
        assert connection.execute("SELECT max(version) FROM schema_version").fetchone() == (
            len(MIGRATIONS),
        )
        assert connection.execute("SELECT id, name FROM sessions").fetchall() == [("s", "kept")]
        assert connection.execute("SELECT id, finding FROM finding_proofs").fetchall() == [
            (4, "F1")
        ]
        assert connection.execute("SELECT last_id FROM proof_counters").fetchall() == [(4,)]
        assert connection.execute(
            "SELECT (SELECT count(*) FROM scenarios), count(*) FROM scenario_counters"
        ).fetchone() == (0, 0)


SCENARIO_ROW = (
    "INSERT INTO scenarios VALUES (?, {id}, 's', 'T', '', '', '[]', 'planner', 'then',"
    " 'draft', 'waiting', ?, ?, 0, 0)"
)
SAVED_FILES = ('{"test_login.py": "assert 1\\n"}', '["pytest", "test_login.py"]')


async def test_scenarios_before_writing_was_kept_read_written_only_with_files_and_command(
    make_old: MakeOld, state: Path
) -> None:
    make_old(BEFORE_SCENARIOS_WRITING, None)
    files, command = SAVED_FILES
    with database(state) as connection:
        (workspace_id,) = connection.execute("SELECT id FROM workspaces").fetchone()
        for scenario_id, row_files, row_command in (
            (1, files, command),
            (2, "{}", "[]"),
            (3, files, "[]"),
            (4, "{}", command),
        ):
            connection.execute(
                SCENARIO_ROW.format(id=scenario_id), (workspace_id, row_files, row_command)
            )

    await (await SqliteStore.open(state)).close()

    with database(state) as connection:
        assert connection.execute("SELECT id, writing FROM scenarios ORDER BY id").fetchall() == [
            (1, "written"),
            (2, "unwritten"),
            (3, "unwritten"),
            (4, "unwritten"),
        ]


@pytest.mark.parametrize(
    "reviews",
    [
        (12, "4", SuperReviewCount(4)),
        (13, "4, 'abc'", SuperReviewCount(4, "abc", 0, {})),
        (14, "4, 'abc', 1, '{}'", SuperReviewCount(4, "abc", 1, {})),
        (
            17,
            "4, 'abc', 1, '{}', '[]', '{}'",
            SuperReviewCount(4, "abc", 1, {}, KnowledgeCount()),
        ),
    ],
)
async def test_an_older_databases_review_counts_upgrade_with_what_it_lacks_empty(
    make_old: MakeOld, state: Path, workspace: Path, reviews: tuple[int, str, SuperReviewCount]
) -> None:
    version, values, count = reviews
    make_old(version, f"INSERT INTO reviews VALUES (?, {values})")
    view = await open_view(state, workspace)
    try:
        assert await view.load_review_count() == count
        assert await view.load_merge_holds() == ()
    finally:
        await view.close()


def test_a_pairs_tables_arent_a_workspaces(state: Path) -> None:
    with closing(sqlite_schema.open_database(state / "orbit.db")) as connection:
        assert not {"task_pairs", "contracts", "peer_messages"} & set(
            sqlite_schema.workspace_tables(connection)
        )


EARLIER_RECORDS = (
    ("covered", '{"spent": {"input_tokens": 30, "output_tokens": 5, "cost_usd": 0.25}}'),
    ("beyond", '{"spent": {"input_tokens": 100, "cost_usd": 1.0, "credits": 0.5, "turns": 4}}'),
    ("never", '{"spent": {"output_tokens": 7, "cache_read_input_tokens": 3}}'),
    ("idle", '{"spent": {}}'),
    ("unspent", '{"name": "no spend"}'),
    ("odd", '{"spent": "plenty"}'),
    ("broken", "not json"),
)

BEFORE_SPENT_BACKFILL = 28

YESTERDAY = "2026-10-21T12:00:00.000000+00:00"

EARLIER_ROWS = (
    ("covered", 30, 9, 0.25),
    ("beyond", 40, 2, 0.25),
)


def make_spent_before_rows(state: Path) -> str:
    with database(state) as connection:
        (workspace_id,) = connection.execute("SELECT id FROM workspaces").fetchone()
        for session, text in EARLIER_RECORDS:
            connection.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, '', ?)",
                (workspace_id, session, session, text),
            )
        for session, inputs, outputs, cost in EARLIER_ROWS:
            connection.execute(
                "INSERT INTO usage VALUES (?, ?, 'coder', NULL, ?, ?, 0, 0, ?, ?, 0)",
                (workspace_id, session, inputs, outputs, cost, YESTERDAY),
            )
    return str(workspace_id)


async def test_upgrading_backfills_what_each_session_spent_beyond_its_rows_as_one_old_row(
    make_old: MakeOld, state: Path
) -> None:
    make_old(BEFORE_SPENT_BACKFILL, None)
    workspace_id = make_spent_before_rows(state)
    store = await SqliteStore.open(state)
    totals = await store.read_usage_totals(datetime(2026, 10, 22, tzinfo=UTC))
    await store.close()
    with database(state) as connection:
        backfilled = connection.execute(
            """SELECT session_id, model, input_tokens, output_tokens, cache_creation_input_tokens,
                cache_read_input_tokens, cost_usd, credits, at
            FROM usage WHERE role = '' ORDER BY session_id"""
        ).fetchall()
    epoch = "1970-01-01T00:00:00.000000+00:00"
    assert backfilled == [
        ("beyond", None, 60, 0, 0, 0, 0.75, 0.5, epoch),
        ("never", None, 0, 7, 0, 3, 0.0, 0.0, epoch),
    ]
    lifetime = Usage(
        input_tokens=130, output_tokens=18, cache_read_input_tokens=3, cost_usd=1.25, credits=0.5
    )
    assert totals.workspaces == {workspace_id: SpendTotals(Usage(), lifetime)}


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
    assert (
        before.replace(microsecond=before.microsecond // 1000 * 1000)
        <= datetime.fromisoformat(rows[str(served)])
        <= after
    )


@contextmanager
def scratch() -> Iterator[sqlite3.Connection]:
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


def query_plan(state: Path, query: str, parameters: tuple[object, ...]) -> list[str]:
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
    parameters = ("w", "s", *sqlite_log._UNREPLAYED_TYPES, 5)
    assert query_plan(state, sqlite_log._RECENT, parameters) == [
        "SEARCH events USING INDEX sqlite_autoindex_events_1 (workspace_id=? AND session_id=?)"
    ]


async def test_a_page_of_shown_events_is_read_by_seq_on_the_primary_key(state: Path) -> None:
    await (await SqliteStore.open(state)).close()
    parameters = ("w", "s", 10, *sqlite_log._UNREPLAYED_TYPES, 5)
    assert query_plan(state, sqlite_log._SHOWN_BEFORE, parameters) == [
        "SEARCH events USING INDEX sqlite_autoindex_events_1 "
        "(workspace_id=? AND session_id=? AND seq<?)"
    ]


async def test_each_workspaces_lifetime_usage_is_summed_on_the_session_index(state: Path) -> None:
    await (await SqliteStore.open(state)).close()
    assert query_plan(state, sqlite_usage._LIFETIME, ()) == ["SCAN usage USING INDEX usage_session"]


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
