import json
import sqlite3
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from orbit.agent.domain.replay import (
    ROLE_NAMING_FIELDS,
    EncodedEvent,
    LogBounds,
    LogPage,
    Newest,
    PagedRole,
    PageLimit,
    SizedEvent,
    encode_event,
    take_newest,
)
from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.task_versions import (
    LogKey,
    TaskList,
    drop_unlisted,
    keep_versions,
    restore_list,
    split_list,
)
from orbit.protocol import (
    UNREPLAYED_EVENT_TYPES,
    EventEnvelope,
    ProtocolError,
    TasksChanged,
    decode_event,
)

type JsonRow = tuple[int, str]
type SizedRow = tuple[int, str, int]

_UNREPLAYED_TYPES = tuple(sorted(UNREPLAYED_EVENT_TYPES))
_SHOWN = f"type NOT IN ({', '.join('?' * len(_UNREPLAYED_TYPES))})"


_ROLE_AGENTS = """SELECT json_extract(json, '$.payload.agent_id') FROM events
    WHERE workspace_id = ?1 AND session_id = ?2 AND type = 'agent_started'
    AND json_extract(json, '$.payload.role') = ?3"""

_ROLE_NAMING_TYPES = {
    field: tuple(sorted(kind for kind, named in ROLE_NAMING_FIELDS.items() if named == field))
    for field in sorted(set(ROLE_NAMING_FIELDS.values()))
}


def _name_role(field: str, kinds: tuple[str, ...]) -> str:
    placeholders = ", ".join("?" * len(kinds))
    return f"(json_extract(json, '$.payload.{field}') = ?3 AND type IN ({placeholders}))"


_OF_ROLE_TYPES = tuple(kind for kinds in _ROLE_NAMING_TYPES.values() for kind in kinds)
_OF_ROLE = "({} OR {})".format(
    "json_extract(json, '$.payload.agent_id') IN (SELECT value FROM json_each(?6))",
    " OR ".join(_name_role(field, kinds) for field, kinds in _ROLE_NAMING_TYPES.items()),
)
"""The condition on an ``events`` row that it's one of a role's events, with the role as the
parameter numbered 3, its agents' ids, a JSON array, as the one numbered 6, and
:data:`_OF_ROLE_TYPES` as the unnumbered ones that follow; so no unnumbered parameter may come
before it in a query."""


_ROLE_FIRST = "SELECT min(seq) FROM ({})".format(
    " UNION ALL ".join(
        f"SELECT seq FROM events WHERE workspace_id = ?1 AND session_id = ?2 AND "
        f"{_name_role(field, kinds)}"
        for field, kinds in _ROLE_NAMING_TYPES.items()
    )
)


ROLE_SCAN_ROWS = 2_000

_SCANNED = """FROM events WHERE workspace_id = ?1 AND session_id = ?2 AND seq < ?4
    ORDER BY seq DESC LIMIT ?5"""

_RECENT = f"""SELECT seq, json, size FROM events WHERE workspace_id = ? AND session_id = ?
    AND {_SHOWN} ORDER BY seq DESC LIMIT ?"""

_SHOWN_BEFORE = f"""SELECT seq, json, size FROM events WHERE workspace_id = ? AND session_id = ?
    AND seq < ? AND {_SHOWN} ORDER BY seq DESC LIMIT ?"""


@dataclass(frozen=True)
class PageAsked:
    before_seq: int
    limit: PageLimit
    role: PagedRole | None = None


class UndecodableEvent(Exception):
    def __init__(self, seq: int, error: ProtocolError) -> None:
        super().__init__(f"event {seq} isn't a valid envelope: {error}")
        self.seq = seq


def max_seq(connection: sqlite3.Connection) -> int:
    (seq,) = connection.execute(
        """SELECT max(coalesce((SELECT max(seq) FROM high_water), 0),
            coalesce((SELECT max(seq) FROM events), 0))"""
    ).fetchone()
    return int(seq)


def _read_sized_rows(cursor: sqlite3.Cursor) -> Iterator[SizedRow]:
    return ((int(seq), str(text), int(size)) for seq, text, size in cursor)


def _take_rows(cursor: sqlite3.Cursor, limit: PageLimit) -> Newest[SizedRow]:
    return take_newest(_read_sized_rows(cursor), lambda row: row[2], limit)


def _decoded(rows: Sequence[JsonRow]) -> list[EventEnvelope]:
    decoded = [_decode(seq, text) for seq, text in reversed(rows)]
    return [envelope for envelope in decoded if envelope is not None]


def _decode_sized(rows: Sequence[SizedRow]) -> list[SizedEvent]:
    decoded = [(_decode(seq, text), size) for seq, text, size in reversed(rows)]
    return [SizedEvent(envelope, size) for envelope, size in decoded if envelope is not None]


def _decode(seq: int, text: str) -> EventEnvelope | None:
    try:
        return decode_event(text)
    except ProtocolError as error:
        raise UndecodableEvent(seq, error) from error


def append(
    connection: sqlite3.Connection,
    workspace: str,
    session_id: str,
    envelopes: Sequence[EventEnvelope],
) -> tuple[int, int]:
    """Add ``envelopes`` to the session ``session_id``'s log, but for those whose ``seq`` it holds
    already, in one transaction; returns how many it added and the highest ``seq`` among
    ``envelopes``, 0 when there's none."""
    key = (workspace, session_id)
    highest = max([0, *(envelope.seq for envelope in envelopes)])
    with transaction(connection):
        sizes = [_insert_event(connection, key, envelope) for envelope in envelopes]
        inserted = [size for size in sizes if size is not None]
        connection.execute(
            """INSERT INTO logs (workspace_id, session_id, size) VALUES (?, ?, ?)
            ON CONFLICT (workspace_id, session_id) DO UPDATE SET size = size + excluded.size""",
            (*key, sum(inserted)),
        )
        reserve(connection, highest)
    return len(inserted), highest


def reserve(connection: sqlite3.Connection, seq: int) -> None:
    """Raise the ``high_water`` mark to ``seq``, so no ``seq`` up to it is handed out again, even
    once its event is deleted."""
    connection.execute("UPDATE high_water SET seq = max(seq, ?)", (seq,))


def _insert_event(
    connection: sqlite3.Connection, key: LogKey, envelope: EventEnvelope
) -> int | None:
    """The bytes it added, or None when the log holds the event's ``seq`` already."""
    payload = envelope.payload
    split = split_list(envelope, payload) if isinstance(payload, TasksChanged) else None
    encoded = encode_event(envelope) if split is None else _encode_shell(split.shell)
    row = (*key, envelope.seq)
    cursor = connection.execute(
        """INSERT INTO events (workspace_id, session_id, seq, type, json, size)
        VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
        (*row, payload.type, encoded.text, encoded.size),
    )
    if cursor.rowcount == 0:
        return None
    return encoded.size if split is None else encoded.size + _list_versions(connection, row, split)


def _encode_shell(shell: str) -> EncodedEvent:
    return EncodedEvent(shell, len(shell.encode()))


def _list_versions(
    connection: sqlite3.Connection, row: tuple[str, str, int], split: TaskList
) -> int:
    version_ids, added = keep_versions(connection, row[:2], split.tasks)
    connection.execute(
        """UPDATE events SET version_ids = ?, size = size + ?
        WHERE workspace_id = ? AND session_id = ? AND seq = ?""",
        (version_ids, len(version_ids), *row),
    )
    return len(version_ids) + added


def read_recent_events(
    connection: sqlite3.Connection, workspace: str, session_id: str, limit: PageLimit
) -> list[SizedEvent]:
    """The session ``session_id``'s last events of the types frontends show within ``limit``, each
    with its logged size, oldest first, but for those of types this orbit doesn't know."""
    rows = connection.execute(
        _RECENT,
        (workspace, session_id, *_UNREPLAYED_TYPES, limit.count + 1),
    )
    return _decode_sized(_take_rows(rows, limit).kept)


def read_events_before(
    connection: sqlite3.Connection, workspace: str, session_id: str, page: PageAsked
) -> LogPage[SizedEvent]:
    """The page of the session ``session_id``'s last events within ``page.limit`` before
    ``page.before_seq`` of the types frontends show, each with its logged size, oldest first, but
    for those of types this orbit doesn't know; only ``page.role``'s when it names one, read from
    no more than :data:`ROLE_SCAN_ROWS` rows."""
    if page.role is None:
        return _read_shown_before(connection, workspace, session_id, page)
    return _read_role_before(connection, workspace, session_id, page, page.role)


def _read_shown_before(
    connection: sqlite3.Connection, workspace: str, session_id: str, page: PageAsked
) -> LogPage[SizedEvent]:
    rows = connection.execute(
        _SHOWN_BEFORE,
        (workspace, session_id, page.before_seq, *_UNREPLAYED_TYPES, page.limit.count + 1),
    )
    return _page(_take_rows(rows, page.limit), None)


def _read_role_before(
    connection: sqlite3.Connection,
    workspace: str,
    session_id: str,
    page: PageAsked,
    role: PagedRole,
) -> LogPage[SizedEvent]:
    if role.first_seq is None or role.first_seq >= page.before_seq:
        return LogPage(())
    scanned = (workspace, session_id, role.name, page.before_seq, ROLE_SCAN_ROWS)
    rows = connection.execute(
        f"""WITH scanned AS (SELECT seq, type, json, size {_SCANNED})
        SELECT seq, json, size FROM scanned WHERE {_OF_ROLE} AND {_SHOWN}
        ORDER BY seq DESC LIMIT ?""",
        (
            *scanned,
            json.dumps(sorted(role.agent_ids)),
            *_OF_ROLE_TYPES,
            *_UNREPLAYED_TYPES,
            page.limit.count + 1,
        ),
    )
    newest = _take_rows(rows, page.limit)
    if newest.more:
        return _page(newest, None)
    (count, oldest) = connection.execute(
        f"SELECT count(*), min(seq) FROM (SELECT seq {_SCANNED})", scanned
    ).fetchone()
    unread = count == ROLE_SCAN_ROWS and oldest > role.first_seq
    return _page(newest, oldest if unread else None)


def _page(newest: Newest[SizedRow], resume_seq: int | None) -> LogPage[SizedEvent]:
    resume = newest.kept[-1][0] if newest.more else resume_seq
    return LogPage(tuple(_decode_sized(newest.kept)), resume)


def read_role(
    connection: sqlite3.Connection, workspace: str, session_id: str, role: str
) -> PagedRole:
    key = (workspace, session_id, role)
    rows = connection.execute(_ROLE_AGENTS, key)
    agent_ids = frozenset(str(agent_id) for (agent_id,) in rows)
    (first,) = connection.execute(_ROLE_FIRST, (*key, *_OF_ROLE_TYPES)).fetchone()
    return PagedRole(role, agent_ids, None if first is None else int(first))


def read_events_after(
    connection: sqlite3.Connection, workspace: str, session_id: str, after_seq: int
) -> list[EventEnvelope]:
    """The session ``session_id``'s events after ``after_seq``, oldest first, but for those of types
    this orbit doesn't know."""
    rows = connection.execute(
        """SELECT seq, json, version_ids FROM events
        WHERE workspace_id = ? AND session_id = ? AND seq > ? ORDER BY seq DESC""",
        (workspace, session_id, after_seq),
    ).fetchall()
    return _decoded([_restore_row(connection, *row) for row in rows])


def _restore_row(
    connection: sqlite3.Connection, seq: int, text: str, version_ids: str | None
) -> JsonRow:
    if version_ids is None:
        return seq, text
    try:
        return seq, restore_list(connection, text, version_ids)
    except ProtocolError as error:
        raise UndecodableEvent(seq, error) from error


_CUT = """WITH newest AS (
        SELECT listed.value AS id, max(events.seq) AS seq
        FROM events, json_each(events.version_ids) AS listed
        WHERE events.workspace_id = ?1 AND events.session_id = ?2 GROUP BY listed.value
    ), versions AS (
        SELECT newest.seq, sum(length(CAST(task_versions.json AS BLOB))) AS size
        FROM newest JOIN task_versions USING (id) GROUP BY newest.seq
    ) SELECT max(seq) FROM (
        SELECT events.seq, row_number() OVER (ORDER BY events.seq DESC) AS place,
            sum(events.size + coalesce(versions.size, 0)) OVER (ORDER BY events.seq DESC) AS kept
        FROM events LEFT JOIN versions USING (seq)
        WHERE events.workspace_id = ?1 AND events.session_id = ?2
    ) WHERE kept >= ?3 AND place > 1"""
"""The newest event to delete so those after it come under the size given as the third parameter,
each task version counted with the newest list holding it, as it goes when that one does."""


def trim(
    connection: sqlite3.Connection, workspace: str, session_id: str, limit: int, target: int
) -> None:
    """Delete the session ``session_id``'s oldest events, if its log is over ``limit`` bytes,
    keeping the latest that together come under ``target``, and always its newest, in one
    transaction."""
    key = (workspace, session_id)
    with transaction(connection):
        row = connection.execute(
            "SELECT size FROM logs WHERE workspace_id = ? AND session_id = ?", key
        ).fetchone()
        if row is None or row[0] <= limit:
            return
        (cut,) = connection.execute(
            _CUT,
            (*key, target),
        ).fetchone()
        connection.execute(
            "DELETE FROM events WHERE workspace_id = ? AND session_id = ? AND seq <= ?",
            (*key, cut),
        )
        drop_unlisted(connection, key)
        connection.execute(
            """UPDATE logs SET
                size = (SELECT coalesce(sum(size), 0) FROM events
                    WHERE workspace_id = ?1 AND session_id = ?2)
                    + (SELECT coalesce(sum(length(CAST(json AS BLOB))), 0) FROM task_versions
                    WHERE workspace_id = ?1 AND session_id = ?2),
                trimmed_seq = coalesce(?3, trimmed_seq)
            WHERE workspace_id = ?1 AND session_id = ?2""",
            (*key, cut),
        )


def log_sizes(connection: sqlite3.Connection) -> dict[str, int]:
    rows = connection.execute("SELECT workspace_id, sum(size) FROM logs GROUP BY workspace_id")
    return {str(workspace): int(size) for workspace, size in rows}


def log_size(connection: sqlite3.Connection, workspace: str) -> int:
    (size,) = connection.execute(
        "SELECT coalesce(sum(size), 0) FROM logs WHERE workspace_id = ?", (workspace,)
    ).fetchone()
    return int(size)


def is_trimmed(connection: sqlite3.Connection, workspace: str, session_id: str) -> bool:
    row = connection.execute(
        "SELECT trimmed_seq FROM logs WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    ).fetchone()
    return row is not None and row[0] > 0


def read_log_bounds(
    connection: sqlite3.Connection, workspace: str, session_id: str, since: int
) -> LogBounds:
    (first,) = connection.execute(
        "SELECT min(seq) FROM events WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    ).fetchone()
    (others,) = connection.execute(
        """SELECT max(
            coalesce((SELECT max(seq) FROM events WHERE workspace_id = ?1 AND session_id != ?2),
                0),
            (SELECT forgotten_seq FROM workspaces WHERE id = ?1))""",
        (workspace, session_id),
    ).fetchone()
    (own,) = connection.execute(
        """SELECT max(seq) FROM (
            SELECT seq FROM events WHERE workspace_id = ?1 AND session_id = ?2 AND seq <= ?3
            UNION ALL SELECT trimmed_seq FROM logs
                WHERE workspace_id = ?1 AND session_id = ?2
                AND trimmed_seq > 0 AND trimmed_seq <= ?3
        )""",
        (workspace, session_id, since),
    ).fetchone()
    return LogBounds(first_seq=first, others_seq=int(others), own_seq=own)


def forget(connection: sqlite3.Connection, workspace: str, session_id: str) -> None:
    """Delete the session ``session_id``'s events as :func:`forget_log` does, in a transaction of
    their own."""
    with transaction(connection):
        forget_log(connection, workspace, session_id)


def forget_log(connection: sqlite3.Connection, workspace: str, session_id: str) -> None:
    """Delete the session ``session_id``'s events and its row in ``logs`` within the caller's
    transaction, raising the workspace's ``forgotten_seq`` to the highest deleted."""
    connection.execute(
        """UPDATE workspaces SET forgotten_seq = max(forgotten_seq, coalesce(
            (SELECT max(seq) FROM events WHERE workspace_id = ?1 AND session_id = ?2), 0))
        WHERE id = ?1""",
        (workspace, session_id),
    )
    connection.execute(
        "DELETE FROM events WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    )
    connection.execute(
        "DELETE FROM task_versions WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    )
    connection.execute(
        "DELETE FROM logs WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    )
