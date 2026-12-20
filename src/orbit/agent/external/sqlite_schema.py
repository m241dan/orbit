"""The SQLite database's schema, upgraded by forward-only migrations, and opening it.

A database is opened in WAL mode and its schema brought up to date, a migration at a time, each in
its own transaction.
"""

import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path

BUSY_TIMEOUT = 5.0
RETRY_DELAY = 0.01

# Each migration's statements, in order; migration ``n`` (from 1) brings the schema to version n.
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
        # Each session's log: the bytes of its events kept, and the highest seq trimmed, if any.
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
        # The highest seq ever appended, in one row, so that seq is never handed out again.
        "CREATE TABLE high_water (seq INTEGER NOT NULL)",
        "INSERT INTO high_water (seq) SELECT coalesce(max(seq), 0) FROM events",
        # The highest seq deleted with a session's log in each workspace.
        "ALTER TABLE workspaces ADD COLUMN forgotten_seq INTEGER NOT NULL DEFAULT 0",
    ),
    (
        # Whether a server serves the workspace.
        "ALTER TABLE workspaces ADD COLUMN served INTEGER NOT NULL DEFAULT 0",
    ),
    (
        # Whether orbit cloned the workspace's repository into its clone directory.
        "ALTER TABLE workspaces ADD COLUMN managed INTEGER NOT NULL DEFAULT 0",
    ),
    (
        # What each finished turn cost, and when it finished, as an ISO UTC time; the model is
        # null for the backend's default.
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
        # When the workspace was last flagged served, as an ISO UTC time; null until it is. Those
        # served already get the migration's time, to the millisecond.
        "ALTER TABLE workspaces ADD COLUMN added_at TEXT",
        """UPDATE workspaces SET added_at = strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now')
        WHERE served""",
    ),
    (
        # Where orbit moved each requirements record whose number another record took, by the
        # path tasks named it by, so a task that still names that path follows it.
        """CREATE TABLE record_moves (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            old_path TEXT NOT NULL,
            new_path TEXT NOT NULL,
            PRIMARY KEY (workspace_id, old_path)
        )""",
    ),
    (
        # What each finished turn cost in credits, apart from dollars; turns recorded before
        # credits were counted cost none.
        "ALTER TABLE usage ADD COLUMN credits REAL NOT NULL DEFAULT 0",
    ),
    (
        # The reports agents saved in each workspace, numbered in it from 1; each one's time is
        # an ISO UTC time.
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
        # The highest report id each workspace ever gave, so a deleted report's id isn't given
        # again; it starts from the highest report already kept.
        """CREATE TABLE report_counters (
            workspace_id TEXT PRIMARY KEY REFERENCES workspaces (id),
            last_id INTEGER NOT NULL
        )""",
        """INSERT INTO report_counters (workspace_id, last_id)
        SELECT workspace_id, max(id) FROM reports GROUP BY workspace_id""",
    ),
    (
        # The commit each workspace's last super review reviewed; null before the first, and
        # for the counts saved before it was kept.
        "ALTER TABLE reviews ADD COLUMN last_super_commit TEXT",
    ),
    (
        # How many super reviews each workspace has had, and the number of the one that last
        # sampled each file, as a JSON object by path; none, and nothing, for the counts saved
        # before they were kept.
        "ALTER TABLE reviews ADD COLUMN super_reviews INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE reviews ADD COLUMN sampled TEXT NOT NULL DEFAULT '{}'",
    ),
    (
        # The named sets holding merges in each workspace, as a JSON array in the order they
        # started; none for the counts saved before holds were kept.
        "ALTER TABLE reviews ADD COLUMN merge_holds TEXT NOT NULL DEFAULT '[]'",
    ),
    (
        # The time each schedule trigger in each workspace last fired, as a JSON object by
        # trigger name of ISO times; none for the counts saved before schedules were kept.
        "ALTER TABLE reviews ADD COLUMN fired TEXT NOT NULL DEFAULT '{}'",
    ),
    (
        # Each saved session's tasks, a row each, at its position in run order, from 0, as JSON;
        # a record saved before keeps its tasks itself, until it's saved again.
        """CREATE TABLE session_tasks (
            workspace_id TEXT NOT NULL REFERENCES workspaces (id),
            session_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            task TEXT NOT NULL,
            PRIMARY KEY (workspace_id, session_id, task_id)
        )""",
    ),
    (
        # Each workspace's knowledge reviews' count, apart from its super reviews': the commit
        # each knowledge trigger last had reviewed, and the concept rotation, as a JSON object;
        # none for the counts saved before knowledge reviews were kept.
        "ALTER TABLE reviews ADD COLUMN knowledge TEXT NOT NULL DEFAULT '{}'",
    ),
    (
        # The batches the server keeps, each one's summary as JSON, by name; they belong to no
        # workspace, so purging one leaves them.
        """CREATE TABLE batches (
            name TEXT PRIMARY KEY,
            record TEXT NOT NULL
        )""",
    ),
    (
        # Each session's events by type, so finding a role's agents reads only the session's
        # agent_started rows rather than all of its log.
        "CREATE INDEX events_type ON events (workspace_id, session_id, type)",
    ),
    (
        # Each workspace's habitat record, one row each, its inputs, verify steps and allowed
        # hosts as JSON and its proven_at an ISO UTC time; and the proofs of its habitats, numbered
        # in each workspace, started and finished at ISO UTC times.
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
        # Pairs of tasks in two workspaces, their contracts, one row per version, its files,
        # services and steps as JSON, and the messages their sides send, in the order sent,
        # each read once its task has read it. They belong to no single workspace, so none has a
        # workspace_id column: purging a workspace deletes the pairs with a side in it, their
        # contracts and messages, by name.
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
        # A task's id is its session's own, so each side of a pair and of a peer message names
        # its session too. Rows saved before name none, and so match no session's task.
        "ALTER TABLE task_pairs ADD COLUMN provider_session_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE task_pairs ADD COLUMN consumer_session_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE peer_messages ADD COLUMN from_session_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE peer_messages ADD COLUMN to_session_id TEXT NOT NULL DEFAULT ''",
        "DROP INDEX peer_messages_to",
        """CREATE INDEX peer_messages_to
            ON peer_messages (to_workspace_id, to_session_id, to_task_id, read)""",
    ),
    (
        # When each peer message was sent, as its reader is told. Nothing sent one before, so
        # the default dates no message a reader sees.
        "ALTER TABLE peer_messages ADD COLUMN sent_at TEXT NOT NULL"
        " DEFAULT '1970-01-01T00:00:00+00:00'",
    ),
    (
        # Each pair by each of its sides, so finding a task's pair, on every start, landing, fix
        # and paired agent's call, reads no other pairs; and contracts and peer messages by their
        # pair, so deleting a workspace's pairs reads none of the others'.
        """CREATE INDEX task_pairs_provider
            ON task_pairs (provider_workspace_id, provider_session_id, provider_task_id)""",
        """CREATE INDEX task_pairs_consumer
            ON task_pairs (consumer_workspace_id, consumer_session_id, consumer_task_id)""",
        "CREATE INDEX contracts_pair ON contracts (pair_id)",
        "CREATE INDEX peer_messages_pair ON peer_messages (pair_id)",
    ),
    (
        # Each pair by the workspace that owns it, so finding a workspace's pairs, on every
        # snapshot and start, reads no other pairs: with the side indexes, each of the
        # workspace's three columns has one.
        "CREATE INDEX task_pairs_owner ON task_pairs (owner_workspace_id)",
    ),
)


class StoreError(Exception):
    """The store can't be opened or backed up, for the reason in the message, which names the
    file."""


@contextmanager
def transaction(
    connection: sqlite3.Connection,
    committing: Callable[[], AbstractContextManager[None]] = nullcontext,
) -> Iterator[None]:
    """A transaction on ``connection`` around the block, committed inside ``committing()`` when
    it ends and rolled back if anything fails, even a cancellation."""
    try:
        connection.execute("BEGIN IMMEDIATE")
        yield
        with committing():
            connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise


def workspace_tables(connection: sqlite3.Connection) -> list[str]:
    """The tables in ``connection``'s database that hold each workspace's records, those with a
    ``workspace_id`` column, by name.

    Found from the schema itself, so a table a migration adds is among them without being listed
    anywhere else.
    """
    found = connection.execute(
        """SELECT master.name FROM sqlite_master AS master
        JOIN pragma_table_info(master.name) AS info ON info.name = 'workspace_id'
        WHERE master.type = 'table' ORDER BY master.name"""
    )
    return [str(name) for (name,) in found.fetchall()]


def _create_files(database: Path) -> None:
    """Create ``database``'s directory (owner-only) and the empty file (owner read-write) if
    they aren't there."""
    try:
        database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(database, os.O_WRONLY | os.O_CREAT, 0o600))
    except OSError as error:
        raise StoreError(f"Couldn't create the database {database}: {error}") from error


def _schema_version(connection: sqlite3.Connection) -> int:
    """The version of ``connection``'s schema, 0 for a new database."""
    connection.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    return _recorded_version(connection)


def _recorded_version(connection: sqlite3.Connection) -> int:
    """The highest version in ``connection``'s ``schema_version`` table, 0 when it's empty."""
    (version,) = connection.execute("SELECT max(version) FROM schema_version").fetchone()
    return int(version or 0)


def _check_supported(version: int, database: Path) -> None:
    """Raises :class:`StoreError` naming ``database`` when its schema ``version`` is newer than
    this orbit's."""
    latest = len(MIGRATIONS)
    if version > latest:
        raise StoreError(
            f"The database {database} has schema version {version}, newer than this orbit's "
            f"{latest}; update orbit to use it."
        )


def _apply(connection: sqlite3.Connection, version: int, database: Path) -> int:
    """Bring ``connection``'s schema to ``version`` in one transaction, rolled back if it fails;
    returns the schema's version once done.

    Another orbit may have upgraded the schema since it was read, so the version is read again
    under the write lock and the migration skipped if it's already applied.

    Raises :class:`StoreError` naming ``database`` when it fails.
    """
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
    """Bring ``connection``'s schema up to date, a migration at a time.

    Raises :class:`StoreError` when the database is newer than this orbit or a migration fails.
    """
    version = _schema_version(connection)
    _check_supported(version, database)
    for pending in range(version + 1, len(MIGRATIONS) + 1):
        _check_supported(_apply(connection, pending, database), database)


def _use_wal(connection: sqlite3.Connection) -> None:
    """Put ``connection``'s database in WAL mode, trying for up to :data:`BUSY_TIMEOUT` seconds.

    While another connection holds a write lock on a database not yet in WAL mode, such as one
    switching it at the same time, SQLite refuses the switch at once rather than waiting, so it's
    tried again until it works or the time is up, when the error is raised.
    """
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
    """Put ``connection`` in WAL mode and bring its schema up to date."""
    _use_wal(connection)
    _migrate(connection, database)


def open_database(database: Path) -> sqlite3.Connection:
    """A connection to ``database``, in WAL mode with its schema up to date.

    Raises :class:`StoreError` naming ``database`` when it can't be opened or set up.
    """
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

    Raises :class:`StoreError` naming ``database`` when it isn't there or can't be opened.
    """
    if not database.exists():
        raise StoreError(f"There's no database {database}, so nothing to back up.")
    uri = f"{database.absolute().as_uri()}?mode=rw"
    try:
        return sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT, isolation_level=None)
    except sqlite3.Error as error:
        raise StoreError(f"Couldn't open the database {database}: {error}") from error
