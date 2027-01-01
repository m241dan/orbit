import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from orbit.protocol.privacy import PRIVATE_DIRECTORY, PRIVATE_FILE
from orbit.wording import word_os_error

BUSY_TIMEOUT = 5.0
RETRY_DELAY = 0.01

MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """CREATE TABLE workspaces (
            id TEXT PRIMARY KEY,
            path TEXT NOT NULL UNIQUE,
            fingerprint TEXT,
            name TEXT NOT NULL
        )""",
        """CREATE TABLE sessions (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            id TEXT NOT NULL,
            name TEXT NOT NULL,
            last_active TEXT NOT NULL,
            record TEXT NOT NULL,
            PRIMARY KEY (workspace_id, id)
        )""",
        """CREATE TABLE reviews (
            workspace_id TEXT PRIMARY KEY REFERENCES workspaces (id),
            since_super INTEGER NOT NULL
        )""",
    ),
    (
        """CREATE TABLE events (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            type TEXT NOT NULL,
            json TEXT NOT NULL,
            size INTEGER NOT NULL,
            PRIMARY KEY (workspace_id, session_id, seq)
        )""",
    ),
    (
        """CREATE TABLE logs (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            size INTEGER NOT NULL,
            trimmed_seq INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (workspace_id, session_id)
        )""",
        """INSERT INTO logs (workspace_id, session_id, size)
        SELECT workspace_id, session_id, sum(size) FROM events GROUP BY workspace_id, session_id""",
    ),
    (
        "CREATE TABLE high_water (seq INTEGER NOT NULL)",
        "INSERT INTO high_water (seq) SELECT coalesce(max(seq), 0) FROM events",
        "ALTER TABLE workspaces ADD COLUMN forgotten_seq INTEGER NOT NULL DEFAULT 0",
    ),
    ("ALTER TABLE workspaces ADD COLUMN served INTEGER NOT NULL DEFAULT 0",),
    ("ALTER TABLE workspaces ADD COLUMN managed INTEGER NOT NULL DEFAULT 0",),
    (
        """CREATE TABLE usage (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            model TEXT,
            input_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            cache_creation_input_tokens INTEGER NOT NULL,
            cache_read_input_tokens INTEGER NOT NULL,
            cost_usd REAL NOT NULL,
            at TEXT NOT NULL
        )""",
        "CREATE INDEX usage_at ON usage (at)",
    ),
    (
        "ALTER TABLE workspaces ADD COLUMN added_at TEXT",
        """UPDATE workspaces SET added_at = strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now')
        WHERE served""",
    ),
    (
        """CREATE TABLE record_moves (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            old_path TEXT NOT NULL,
            new_path TEXT NOT NULL,
            PRIMARY KEY (workspace_id, old_path)
        )""",
    ),
    ("ALTER TABLE usage ADD COLUMN credits REAL NOT NULL DEFAULT 0",),
    (
        """CREATE TABLE reports (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            id INTEGER NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            author TEXT NOT NULL,
            session_id TEXT NOT NULL,
            at TEXT NOT NULL,
            PRIMARY KEY (workspace_id, id)
        )""",
    ),
    (
        """CREATE TABLE report_counters (
            workspace_id TEXT PRIMARY KEY REFERENCES workspaces (id),
            last_id INTEGER NOT NULL
        )""",
        """INSERT INTO report_counters (workspace_id, last_id)
        SELECT workspace_id, max(id) FROM reports GROUP BY workspace_id""",
    ),
    ("ALTER TABLE reviews ADD COLUMN last_super_commit TEXT",),
    (
        "ALTER TABLE reviews ADD COLUMN super_reviews INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE reviews ADD COLUMN sampled TEXT NOT NULL DEFAULT '{}'",
    ),
    ("ALTER TABLE reviews ADD COLUMN merge_holds TEXT NOT NULL DEFAULT '[]'",),
    ("ALTER TABLE reviews ADD COLUMN fired TEXT NOT NULL DEFAULT '{}'",),
    (
        """CREATE TABLE session_tasks (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            task TEXT NOT NULL,
            PRIMARY KEY (workspace_id, session_id, task_id)
        )""",
    ),
    ("ALTER TABLE reviews ADD COLUMN knowledge TEXT NOT NULL DEFAULT '{}'",),
    (
        """CREATE TABLE batches (
            name TEXT PRIMARY KEY,
            record TEXT NOT NULL
        )""",
    ),
    ("CREATE INDEX events_type ON events (workspace_id, session_id, type)",),
    (
        """CREATE TABLE habitats (
            workspace_id TEXT PRIMARY KEY REFERENCES workspaces (id),
            source TEXT NOT NULL,
            dockerfile_path TEXT,
            target TEXT,
            base_digest TEXT,
            habitat_digest TEXT,
            slice_digest TEXT,
            inputs TEXT NOT NULL,
            verify TEXT NOT NULL,
            allowed_hosts TEXT NOT NULL,
            state TEXT NOT NULL,
            built_at_commit TEXT,
            proven_at TEXT,
            last_failure TEXT
        )""",
        """CREATE TABLE habitat_proofs (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            id INTEGER,
            digest TEXT NOT NULL,
            commit_id TEXT NOT NULL,
            started TEXT NOT NULL,
            finished TEXT,
            outcome TEXT,
            output TEXT,
            PRIMARY KEY (workspace_id, id)
        )""",
    ),
    (
        """CREATE TABLE task_pairs (
            id TEXT PRIMARY KEY,
            owner_workspace_id TEXT NOT NULL,
            provider_workspace_id TEXT NOT NULL,
            provider_task_id TEXT NOT NULL,
            consumer_workspace_id TEXT NOT NULL,
            consumer_task_id TEXT NOT NULL,
            contract_id TEXT NOT NULL,
            state TEXT NOT NULL,
            messages_used INTEGER NOT NULL,
            revisions_used INTEGER NOT NULL
        )""",
        """CREATE TABLE contracts (
            id TEXT NOT NULL,
            version INTEGER NOT NULL,
            pair_id TEXT NOT NULL,
            text TEXT NOT NULL,
            files TEXT NOT NULL,
            services TEXT NOT NULL,
            steps TEXT NOT NULL,
            PRIMARY KEY (id, version)
        )""",
        """CREATE TABLE peer_messages (
            id TEXT PRIMARY KEY,
            pair_id TEXT NOT NULL,
            from_workspace_id TEXT NOT NULL,
            from_task_id TEXT NOT NULL,
            to_workspace_id TEXT NOT NULL,
            to_task_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            text TEXT NOT NULL,
            read INTEGER NOT NULL DEFAULT 0
        )""",
        "CREATE INDEX peer_messages_to ON peer_messages (to_workspace_id, to_task_id, read)",
    ),
    (
        "ALTER TABLE task_pairs ADD COLUMN provider_session_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE task_pairs ADD COLUMN consumer_session_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE peer_messages ADD COLUMN from_session_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE peer_messages ADD COLUMN to_session_id TEXT NOT NULL DEFAULT ''",
        "DROP INDEX peer_messages_to",
        """CREATE INDEX peer_messages_to
            ON peer_messages (to_workspace_id, to_session_id, to_task_id, read)""",
    ),
    (
        "ALTER TABLE peer_messages ADD COLUMN sent_at TEXT NOT NULL"
        " DEFAULT '1970-01-01T00:00:00+00:00'",
    ),
    (
        """CREATE INDEX task_pairs_provider
            ON task_pairs (provider_workspace_id, provider_session_id, provider_task_id)""",
        """CREATE INDEX task_pairs_consumer
            ON task_pairs (consumer_workspace_id, consumer_session_id, consumer_task_id)""",
        "CREATE INDEX contracts_pair ON contracts (pair_id)",
        "CREATE INDEX peer_messages_pair ON peer_messages (pair_id)",
    ),
    ("CREATE INDEX task_pairs_owner ON task_pairs (owner_workspace_id)",),
    (
        """CREATE TABLE task_versions (
            id INTEGER PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            digest BLOB NOT NULL,
            json TEXT NOT NULL,
            UNIQUE (workspace_id, session_id, digest)
        )""",
        "ALTER TABLE events ADD COLUMN version_ids TEXT",
    ),
    ("CREATE INDEX usage_session ON usage (workspace_id, session_id)",),
    (
        """INSERT INTO usage (workspace_id, session_id, role, model, input_tokens, output_tokens,
            cache_creation_input_tokens, cache_read_input_tokens, cost_usd, credits, at)
        WITH spent AS (
            SELECT workspace_id, id AS session_id,
                CASE
                    WHEN NOT json_valid(record) THEN NULL
                    WHEN json_type(record, '$.spent') = 'object'
                        THEN json_extract(record, '$.spent')
                END AS spent
            FROM sessions
        ), recorded AS (
            SELECT workspace_id, session_id, sum(input_tokens) AS input_tokens,
                sum(output_tokens) AS output_tokens,
                sum(cache_creation_input_tokens) AS cache_creation_input_tokens,
                sum(cache_read_input_tokens) AS cache_read_input_tokens,
                sum(cost_usd) AS cost_usd, sum(credits) AS credits
            FROM usage GROUP BY workspace_id, session_id
        ), earlier AS (
            SELECT spent.workspace_id, spent.session_id,
                max(coalesce(json_extract(spent, '$.input_tokens'), 0)
                    - coalesce(recorded.input_tokens, 0), 0) AS input_tokens,
                max(coalesce(json_extract(spent, '$.output_tokens'), 0)
                    - coalesce(recorded.output_tokens, 0), 0) AS output_tokens,
                max(coalesce(json_extract(spent, '$.cache_creation_input_tokens'), 0)
                    - coalesce(recorded.cache_creation_input_tokens, 0), 0)
                    AS cache_creation_input_tokens,
                max(coalesce(json_extract(spent, '$.cache_read_input_tokens'), 0)
                    - coalesce(recorded.cache_read_input_tokens, 0), 0)
                    AS cache_read_input_tokens,
                max(coalesce(json_extract(spent, '$.cost_usd'), 0)
                    - coalesce(recorded.cost_usd, 0), 0) AS cost_usd,
                max(coalesce(json_extract(spent, '$.credits'), 0)
                    - coalesce(recorded.credits, 0), 0) AS credits
            FROM spent LEFT JOIN recorded USING (workspace_id, session_id)
            WHERE spent IS NOT NULL
        )
        SELECT workspace_id, session_id, '', NULL, input_tokens, output_tokens,
            cache_creation_input_tokens, cache_read_input_tokens, cost_usd, credits,
            '1970-01-01T00:00:00.000000+00:00'
        FROM earlier
        WHERE input_tokens + output_tokens + cache_creation_input_tokens
            + cache_read_input_tokens + cost_usd + credits > 0""",
    ),
    (
        """CREATE TABLE finding_proofs (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            id INTEGER NOT NULL,
            session_id TEXT NOT NULL,
            review TEXT NOT NULL,
            finding TEXT NOT NULL,
            commit_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            files TEXT NOT NULL,
            command TEXT NOT NULL,
            place TEXT,
            note TEXT NOT NULL,
            output TEXT NOT NULL,
            state TEXT NOT NULL,
            at TEXT NOT NULL,
            PRIMARY KEY (workspace_id, id)
        )""",
        "CREATE INDEX finding_proofs_session ON finding_proofs (workspace_id, session_id)",
    ),
    ("ALTER TABLE finding_proofs ADD COLUMN task TEXT",),
    ("ALTER TABLE finding_proofs ADD COLUMN folder_command TEXT",),
    ("ALTER TABLE finding_proofs ADD COLUMN hidden TEXT",),
    (
        """CREATE TABLE proof_counters (
            workspace_id TEXT PRIMARY KEY REFERENCES workspaces (id),
            last_id INTEGER NOT NULL
        )""",
        """INSERT INTO proof_counters (workspace_id, last_id)
        SELECT workspace_id, max(id) FROM finding_proofs GROUP BY workspace_id""",
    ),
    (
        """CREATE TABLE scenarios (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            id INTEGER NOT NULL,
            session_id TEXT NOT NULL,
            title TEXT NOT NULL,
            sentence TEXT NOT NULL,
            interface TEXT NOT NULL,
            needs TEXT NOT NULL,
            author TEXT NOT NULL,
            at TEXT NOT NULL,
            approval TEXT NOT NULL,
            status TEXT NOT NULL,
            files TEXT NOT NULL,
            command TEXT NOT NULL,
            fix_attempts INTEGER NOT NULL,
            write_attempts INTEGER NOT NULL,
            PRIMARY KEY (workspace_id, id)
        )""",
        "CREATE INDEX scenarios_session ON scenarios (workspace_id, session_id)",
    ),
    (
        """CREATE TABLE scenario_counters (
            workspace_id TEXT PRIMARY KEY REFERENCES workspaces (id),
            last_id INTEGER NOT NULL
        )""",
    ),
    (
        "ALTER TABLE scenarios ADD COLUMN writing TEXT NOT NULL DEFAULT 'unwritten'",
        """UPDATE scenarios SET writing = 'written'
        WHERE files != '{}' AND command != '[]'""",
    ),
    ("ALTER TABLE scenarios ADD COLUMN last_output TEXT",),
    ("ALTER TABLE scenarios ADD COLUMN question TEXT",),
    ("ALTER TABLE scenarios ADD COLUMN last_seed TEXT",),
    (
        """CREATE TABLE background_findings (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            set_name TEXT NOT NULL,
            key TEXT NOT NULL,
            reported_at TEXT NOT NULL,
            PRIMARY KEY (workspace_id, set_name, key)
        )""",
    ),
    ("ALTER TABLE scenarios ADD COLUMN listing TEXT NOT NULL DEFAULT 'unlisted'",),
    (
        """CREATE TABLE turn_memory (
            id INTEGER PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            role TEXT NOT NULL,
            started_at TEXT NOT NULL,
            seconds REAL NOT NULL,
            held_bytes INTEGER,
            highest_anon_bytes INTEGER NOT NULL,
            highest_swap_bytes INTEGER NOT NULL,
            times_at_limit INTEGER NOT NULL,
            killed TEXT NOT NULL CHECK (killed IN ('killed', 'not_killed'))
        )""",
        "CREATE INDEX turn_memory_workspace ON turn_memory (workspace_id, id)",
    ),
    (
        """CREATE TABLE recipe_images (
            id INTEGER PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            name TEXT NOT NULL,
            habitat_digest TEXT NOT NULL,
            slice_digest TEXT NOT NULL,
            allowed_hosts TEXT NOT NULL,
            proof_id INTEGER,
            session_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            files TEXT NOT NULL,
            UNIQUE (workspace_id, name)
        )""",
    ),
    (
        "ALTER TABLE recipe_images ADD COLUMN base_recipe TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE recipe_images ADD COLUMN dockerfile_path TEXT",
        "ALTER TABLE recipe_images ADD COLUMN target TEXT",
    ),
    (
        "ALTER TABLE scenarios ADD COLUMN unrecorded_count INTEGER",
        "ALTER TABLE scenarios ADD COLUMN unrecorded_since TEXT",
        "ALTER TABLE scenarios ADD COLUMN unrecorded_reason TEXT",
    ),
    (
        "ALTER TABLE scenarios ADD COLUMN without TEXT",
        "ALTER TABLE scenarios ADD COLUMN adds TEXT",
    ),
    (
        "ALTER TABLE scenarios ADD COLUMN verdict_kind TEXT",
        "ALTER TABLE scenarios ADD COLUMN verdict_words TEXT",
        "ALTER TABLE scenarios ADD COLUMN stopped TEXT",
    ),
    ("ALTER TABLE scenarios ADD COLUMN approved_by TEXT",),
    (
        """CREATE TABLE scenario_history (
            id INTEGER PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            scenario_id INTEGER NOT NULL,
            at TEXT NOT NULL,
            kind TEXT NOT NULL,
            task_id TEXT,
            words TEXT,
            count INTEGER NOT NULL,
            result TEXT
        )""",
        """CREATE INDEX scenario_history_scenario
        ON scenario_history (workspace_id, session_id, scenario_id)""",
    ),
    (
        """CREATE TABLE finding_details (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            review TEXT NOT NULL,
            task_id TEXT NOT NULL,
            finding TEXT NOT NULL,
            body TEXT NOT NULL,
            note TEXT,
            PRIMARY KEY (workspace_id, session_id, task_id, finding)
        )""",
    ),
    ("ALTER TABLE recipe_images ADD COLUMN verify TEXT",),
)


class StoreError(Exception):
    pass


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """A transaction on ``connection`` around the block, committed when it ends and rolled back
    if anything fails, even a cancellation."""
    try:
        connection.execute("BEGIN IMMEDIATE")
        yield
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise


def workspace_tables(connection: sqlite3.Connection) -> list[str]:
    found = connection.execute(
        """SELECT master.name FROM sqlite_master AS master
        JOIN pragma_table_info(master.name) AS info ON info.name = 'workspace_id'
        WHERE master.type = 'table' ORDER BY master.name"""
    )
    return [str(name) for (name,) in found.fetchall()]


def _create_files(database: Path) -> None:
    try:
        database.parent.mkdir(mode=PRIVATE_DIRECTORY, parents=True, exist_ok=True)
        os.close(os.open(database, os.O_WRONLY | os.O_CREAT, PRIVATE_FILE))
    except OSError as error:
        raise StoreError(
            f"Couldn't create the database {database}: {word_os_error(error)}"
        ) from error


def _schema_version(connection: sqlite3.Connection) -> int:
    connection.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    return _recorded_version(connection)


def _recorded_version(connection: sqlite3.Connection) -> int:
    (version,) = connection.execute("SELECT max(version) FROM schema_version").fetchone()
    return int(version or 0)


def _check_supported(version: int, database: Path) -> None:
    latest = len(MIGRATIONS)
    if version > latest:
        raise StoreError(
            f"The database {database} has schema version {version}, newer than this orbit's "
            f"{latest}; update orbit to use it."
        )


def _apply(connection: sqlite3.Connection, version: int, database: Path) -> int:
    """Bring ``connection``'s schema to ``version`` in one transaction, reading the version again
    under the write lock and skipping a migration another orbit already applied; returns the
    schema's version once done."""
    try:
        with transaction(connection):
            current = _recorded_version(connection)
            if current < version:
                for statement in MIGRATIONS[version - 1]:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
    except sqlite3.Error as error:
        message = f"Couldn't upgrade the database {database} to schema version {version}: {error}"
        raise StoreError(message) from error
    return max(current, version)


def _migrate(connection: sqlite3.Connection, database: Path) -> None:
    version = _schema_version(connection)
    _check_supported(version, database)
    for pending in range(version + 1, len(MIGRATIONS) + 1):
        _check_supported(_apply(connection, pending, database), database)


def _use_wal(connection: sqlite3.Connection) -> None:
    """Put ``connection``'s database in WAL mode, trying again for up to :data:`BUSY_TIMEOUT`
    seconds, as SQLite refuses the switch at once while another connection holds a write lock."""
    deadline = time.monotonic() + BUSY_TIMEOUT
    while True:
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
        time.sleep(RETRY_DELAY)


def _set_up(connection: sqlite3.Connection, database: Path) -> None:
    _use_wal(connection)
    _migrate(connection, database)


def open_database(database: Path) -> sqlite3.Connection:
    """A connection to ``database``, in WAL mode with its schema up to date. Raises
    :class:`StoreError` naming ``database`` when it can't be opened or set up."""
    _create_files(database)
    try:
        connection = sqlite3.connect(database, timeout=BUSY_TIMEOUT, isolation_level=None)
    except sqlite3.Error as error:
        raise StoreError(f"Couldn't open the database {database}: {error}") from error
    try:
        _set_up(connection, database)
    except sqlite3.Error as error:
        connection.close()
        raise StoreError(f"Couldn't open the database {database}: {error}") from error
    except BaseException:
        connection.close()
        raise
    return connection


def open_existing(database: Path) -> sqlite3.Connection:
    """A connection to ``database`` as it stands, creating, upgrading and registering nothing.
    Raises :class:`StoreError` naming ``database`` when it isn't there or can't be opened."""
    if not database.exists():
        raise StoreError(f"There's no database {database}, so nothing to back up.")
    uri = f"{database.absolute().as_uri()}?mode=rw"
    try:
        return sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT, isolation_level=None)
    except sqlite3.Error as error:
        raise StoreError(f"Couldn't open the database {database}: {error}") from error
