"""The events' log in the SQLite database: each session's events in a workspace, appended, read,
trimmed and forgotten, as functions over a connection, run by :mod:`sqlite_store` on its thread.

Each session's log has a row in ``logs`` with the size of its events, kept as they're appended
and trimmed, and the highest ``seq`` trimmed from it. ``high_water`` holds the highest ``seq`` ever
appended or reserved, so that none is handed out again once its event is deleted, or when it was
never logged, and each workspace's ``forgotten_seq`` the highest deleted with a session's log,
which counts as another session's.
"""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from orbit.agent.domain.replay import ROLE_NAMING_FIELDS, LogBounds, LogPage, PagedRole
from orbit.agent.external.sqlite_schema import transaction
from orbit.protocol import HIDDEN_EVENT_TYPES, EventEnvelope, ProtocolError, decode_event, encode

type EventRow = tuple[str, str, int, str, str, int]
type JsonRow = tuple[int, str]

_HIDDEN_TYPES = tuple(sorted(HIDDEN_EVENT_TYPES))
_SHOWN = f"type NOT IN ({', '.join('?' * len(_HIDDEN_TYPES))})"
"""The condition on an ``events`` row that its type is shown, with :data:`_HIDDEN_TYPES` as its
parameters."""


_ROLE_AGENTS = """SELECT json_extract(json, '$.payload.agent_id') FROM events
    WHERE workspace_id = ?1 AND session_id = ?2 AND type = 'agent_started'
    AND json_extract(json, '$.payload.role') = ?3"""
"""The ids of the agents a session's ``AgentStarted`` events started in a role, with the
workspace, the session and the role as the parameters numbered 1, 2 and 3; the ``events_type``
index keeps it to the session's ``agent_started`` rows."""

_ROLE_NAMING_TYPES = {
    field: tuple(sorted(kind for kind, named in ROLE_NAMING_FIELDS.items() if named == field))
    for field in sorted(set(ROLE_NAMING_FIELDS.values()))
}
"""The types of the events naming a role as their own, by the payload field that names it."""


def _name_role(field: str, kinds: tuple[str, ...]) -> str:
    """The condition on an ``events`` row that its payload's ``field`` is the role, parameter 3,
    and it's of one of the types ``kinds``, with them as its unnumbered parameters; the role
    comes first, so that it's numbered before them in a query naming nothing else before."""
    placeholders = ", ".join("?" * len(kinds))
    return f"(json_extract(json, '$.payload.{field}') = ?3 AND type IN ({placeholders}))"


_OF_ROLE_TYPES = tuple(kind for kinds in _ROLE_NAMING_TYPES.values() for kind in kinds)
_OF_ROLE = "({} OR {})".format(
    "json_extract(json, '$.payload.agent_id') IN (SELECT value FROM json_each(?6))",
    " OR ".join(_name_role(field, kinds) for field, kinds in _ROLE_NAMING_TYPES.items()),
)
"""The condition on an ``events`` row that it's one of a role's events, as
:func:`~orbit.agent.domain.replay.select_role_events` picks them, with the role as the
parameter numbered 3, the ids of its agents, a JSON array, as the one numbered 6, and
:data:`_OF_ROLE_TYPES` as the unnumbered ones that follow; so no unnumbered parameter may come
before it in a query."""


_ROLE_FIRST = "SELECT min(seq) FROM ({})".format(
    " UNION ALL ".join(
        f"SELECT seq FROM events WHERE workspace_id = ?1 AND session_id = ?2 AND "
        f"{_name_role(field, kinds)}"
        for field, kinds in _ROLE_NAMING_TYPES.items()
    )
)
"""The ``seq`` of a session's oldest event naming a role as its own, with the workspace, the
session and the role as the parameters numbered 1, 2 and 3, and :data:`_OF_ROLE_TYPES` as the
unnumbered ones; one select for each field naming a role, each with only the types it names,
so that the ``events_type`` index keeps each to those types' rows, which ``min`` alone would
trade for a walk back over the session's log by ``seq``."""


ROLE_SCAN_ROWS = 2_000
"""The most rows of a session's log one page of a role's events reads, hidden events and
other roles' included, so that a role seldom or never in the log costs a page a bounded pass
over the stored JSON, and the database's thread is soon free for the writes waiting on it."""

_SCANNED = """FROM events WHERE workspace_id = ?1 AND session_id = ?2 AND seq < ?4
    ORDER BY seq DESC LIMIT ?5"""
"""Where a session's last rows before a ``seq`` come from, with the workspace, the session, the
``seq`` and how many as the parameters numbered 1, 2, 4 and 5."""

_RECENT = f"""SELECT seq, json FROM events WHERE workspace_id = ? AND session_id = ? AND {_SHOWN}
    ORDER BY seq DESC LIMIT ?"""
"""A session's last rows of the types frontends show, with the workspace, the session,
:data:`_HIDDEN_TYPES` and how many as its parameters, in that order."""

_SHOWN_BEFORE = f"""SELECT seq, json FROM events WHERE workspace_id = ? AND session_id = ?
    AND seq < ? AND {_SHOWN} ORDER BY seq DESC LIMIT ?"""
"""A session's last rows before a ``seq`` of the types frontends show, with the workspace, the
session, the ``seq``, :data:`_HIDDEN_TYPES` and how many as its parameters, in that order."""


@dataclass(frozen=True)
class PageAsked:
    """A page of a session's log asked for: its last ``limit`` events before ``before_seq``,
    only the ``role``'s when there's one."""

    before_seq: int
    limit: int
    role: PagedRole | None = None


class UndecodableEvent(Exception):
    """A logged event whose JSON isn't a valid envelope, as a corrupt row or one a later
    protocol changed isn't: the message names its ``seq`` and says why."""

    def __init__(self, seq: int, error: ProtocolError) -> None:
        super().__init__(f"event {seq} isn't a valid envelope: {error}")
        self.seq = seq


def max_seq(connection: sqlite3.Connection) -> int:
    """The highest ``seq`` ever appended to ``connection``'s log or reserved there, 0 when
    there's none: the higher of its mark and its ``events`` table's highest."""
    (seq,) = connection.execute(
        """SELECT max(coalesce((SELECT max(seq) FROM high_water), 0),
            coalesce((SELECT max(seq) FROM events), 0))"""
    ).fetchone()
    return int(seq)


def _event_row(workspace: str, session_id: str, envelope: EventEnvelope) -> EventRow:
    """``envelope``'s row in the ``events`` table, as an event of the session ``session_id`` in
    the workspace ``workspace``: its JSON as sent, and that JSON's size in bytes."""
    text = encode(envelope)
    return (workspace, session_id, envelope.seq, envelope.payload.type, text, len(text.encode()))


def _json_rows(cursor: sqlite3.Cursor) -> list[JsonRow]:
    """The ``seq`` and JSON of each row ``cursor`` selected, in its order."""
    return [(int(seq), str(text)) for seq, text in cursor]


def _decoded(rows: Sequence[JsonRow]) -> list[EventEnvelope]:
    """The events whose ``seq`` and JSON ``rows`` hold, latest first, decoded oldest first, but
    for those of types this orbit doesn't know; raises :class:`UndecodableEvent` for a row
    whose JSON isn't a valid envelope."""
    decoded = [_decode(seq, text) for seq, text in reversed(rows)]
    return [envelope for envelope in decoded if envelope is not None]


def _decode(seq: int, text: str) -> EventEnvelope | None:
    """The envelope the event ``seq``'s JSON ``text`` holds, or ``None`` for one of a type this
    orbit doesn't know; raises :class:`UndecodableEvent` if it holds neither."""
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
    """Add ``envelopes`` to the session ``session_id``'s log in the workspace ``workspace``, but
    for those whose ``seq`` it holds already, as when parked events are imported again, in one
    transaction; returns how many it added and the highest ``seq`` among ``envelopes``, 0 when
    there's none."""
    rows = [_event_row(workspace, session_id, envelope) for envelope in envelopes]
    highest = max([0, *(envelope.seq for envelope in envelopes)])
    with transaction(connection):
        inserted = [row for row in rows if _insert_event(connection, row)]
        added = sum(row[5] for row in inserted)
        connection.execute(
            """INSERT INTO logs (workspace_id, session_id, size) VALUES (?, ?, ?)
            ON CONFLICT (workspace_id, session_id) DO UPDATE SET size = size + excluded.size""",
            (workspace, session_id, added),
        )
        reserve(connection, highest)
    return len(inserted), highest


def reserve(connection: sqlite3.Connection, seq: int) -> None:
    """Raise the ``high_water`` mark to ``seq``."""
    connection.execute("UPDATE high_water SET seq = max(seq, ?)", (seq,))


def _insert_event(connection: sqlite3.Connection, row: EventRow) -> bool:
    """Add ``row`` to the ``events`` table unless its ``seq`` is there; returns whether it was
    added."""
    cursor = connection.execute(
        """INSERT INTO events (workspace_id, session_id, seq, type, json, size)
        VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
        row,
    )
    return cursor.rowcount > 0


def recent(
    connection: sqlite3.Connection, workspace: str, session_id: str, limit: int
) -> list[EventEnvelope]:
    """The session ``session_id``'s last ``limit`` events in the workspace ``workspace`` of the
    types frontends show, oldest first, but for those of types this orbit doesn't know."""
    rows = connection.execute(
        _RECENT,
        (workspace, session_id, *_HIDDEN_TYPES, limit),
    )
    return _decoded(_json_rows(rows))


def before(
    connection: sqlite3.Connection, workspace: str, session_id: str, page: PageAsked
) -> LogPage:
    """The page of the session ``session_id``'s last ``page.limit`` events in the workspace
    ``workspace`` before ``page.before_seq`` of the types frontends show, oldest first, but for
    those of types this orbit doesn't know, and where earlier shown ones remain to be read from;
    only ``page.role``'s events when it names one, read from no more than
    :data:`ROLE_SCAN_ROWS` rows."""
    if page.role is None:
        return _read_shown_before(connection, workspace, session_id, page)
    return _read_role_before(connection, workspace, session_id, page, page.role)


def _read_shown_before(
    connection: sqlite3.Connection, workspace: str, session_id: str, page: PageAsked
) -> LogPage:
    """The page :func:`before` reads without a role."""
    rows = connection.execute(
        _SHOWN_BEFORE,
        (workspace, session_id, page.before_seq, *_HIDDEN_TYPES, page.limit + 1),
    )
    return _page(_json_rows(rows), page.limit, None)


def _read_role_before(
    connection: sqlite3.Connection,
    workspace: str,
    session_id: str,
    page: PageAsked,
    role: PagedRole,
) -> LogPage:
    """The page :func:`before` reads of ``role``'s events, from the last :data:`ROLE_SCAN_ROWS`
    rows before ``page.before_seq``; when those are all it read, they hold no more than
    ``page.limit`` of the role's and they stop short of its first, it resumes from the oldest of
    them. It reads none when the role has no events before ``page.before_seq``."""
    if role.first_seq is None or role.first_seq >= page.before_seq:
        return LogPage(())
    scanned = (workspace, session_id, role.name, page.before_seq, ROLE_SCAN_ROWS)
    rows = connection.execute(
        f"""WITH scanned AS (SELECT seq, type, json {_SCANNED}) SELECT seq, json FROM scanned
        WHERE {_OF_ROLE} AND {_SHOWN} ORDER BY seq DESC LIMIT ?""",
        (
            *scanned,
            json.dumps(sorted(role.agent_ids)),
            *_OF_ROLE_TYPES,
            *_HIDDEN_TYPES,
            page.limit + 1,
        ),
    )
    json_rows = _json_rows(rows)
    if len(json_rows) > page.limit:
        return _page(json_rows, page.limit, None)
    (count, oldest) = connection.execute(
        f"SELECT count(*), min(seq) FROM (SELECT seq {_SCANNED})", scanned
    ).fetchone()
    unread = count == ROLE_SCAN_ROWS and oldest > role.first_seq
    return _page(json_rows, page.limit, oldest if unread else None)


def _page(rows: Sequence[JsonRow], limit: int, resume_seq: int | None) -> LogPage:
    """The page of the last ``limit`` of the events whose ``seq`` and JSON ``rows`` hold, latest
    first: resuming from the oldest of those when ``rows`` hold more than ``limit``, else from
    ``resume_seq``."""
    kept = rows[:limit]
    resume = kept[-1][0] if len(rows) > limit else resume_seq
    return LogPage(tuple(_decoded(kept)), resume)


def read_role(
    connection: sqlite3.Connection, workspace: str, session_id: str, role: str
) -> PagedRole:
    """The role ``role`` as the session ``session_id``'s log in the workspace ``workspace``
    knows it: the ids of the agents its ``AgentStarted`` events started in it, and the ``seq``
    of its oldest event naming it as its own."""
    key = (workspace, session_id, role)
    rows = connection.execute(_ROLE_AGENTS, key)
    agent_ids = frozenset(str(agent_id) for (agent_id,) in rows)
    (first,) = connection.execute(_ROLE_FIRST, (*key, *_OF_ROLE_TYPES)).fetchone()
    return PagedRole(role, agent_ids, None if first is None else int(first))


def after(
    connection: sqlite3.Connection, workspace: str, session_id: str, after_seq: int
) -> list[EventEnvelope]:
    """The session ``session_id``'s events in the workspace ``workspace`` after ``after_seq``,
    oldest first, but for those of types this orbit doesn't know."""
    rows = connection.execute(
        """SELECT seq, json FROM events WHERE workspace_id = ? AND session_id = ? AND seq > ?
        ORDER BY seq DESC""",
        (workspace, session_id, after_seq),
    )
    return _decoded(_json_rows(rows))


def trim(
    connection: sqlite3.Connection, workspace: str, session_id: str, limit: int, target: int
) -> None:
    """Delete the session ``session_id``'s oldest events in the workspace ``workspace``, if its
    log is over ``limit`` bytes, keeping the latest that together come under ``target``, and
    always its newest, in one transaction: a newest event of ``target`` bytes or more is kept
    alone, over ``target`` or even ``limit`` until a later one is appended."""
    key = (workspace, session_id)
    with transaction(connection):
        row = connection.execute(
            "SELECT size FROM logs WHERE workspace_id = ? AND session_id = ?", key
        ).fetchone()
        if row is None or row[0] <= limit:
            return
        # An event goes when it and those after it come to the target or more, but the
        # newest stays so that reopening the session shows where it was.
        (cut,) = connection.execute(
            """SELECT max(seq) FROM (
                SELECT seq, sum(size) OVER (ORDER BY seq DESC) AS kept,
                    row_number() OVER (ORDER BY seq DESC) AS place FROM events
                WHERE workspace_id = ? AND session_id = ?
            ) WHERE kept >= ? AND place > 1""",
            (*key, target),
        ).fetchone()
        connection.execute(
            "DELETE FROM events WHERE workspace_id = ? AND session_id = ? AND seq <= ?",
            (*key, cut),
        )
        connection.execute(
            """UPDATE logs SET
                size = (SELECT coalesce(sum(size), 0) FROM events
                    WHERE workspace_id = ?1 AND session_id = ?2),
                trimmed_seq = coalesce(?3, trimmed_seq)
            WHERE workspace_id = ?1 AND session_id = ?2""",
            (*key, cut),
        )


def log_sizes(connection: sqlite3.Connection) -> dict[str, int]:
    """The bytes the logs of each workspace's sessions hold, by the workspace's id, for those
    with a log."""
    rows = connection.execute("SELECT workspace_id, sum(size) FROM logs GROUP BY workspace_id")
    return {str(workspace): int(size) for workspace, size in rows}


def log_size(connection: sqlite3.Connection, workspace: str) -> int:
    """The bytes the logs of the workspace ``workspace``'s sessions hold."""
    (size,) = connection.execute(
        "SELECT coalesce(sum(size), 0) FROM logs WHERE workspace_id = ?", (workspace,)
    ).fetchone()
    return int(size)


def trimmed(connection: sqlite3.Connection, workspace: str, session_id: str) -> bool:
    """Whether events were ever trimmed from the session ``session_id``'s log in the workspace
    ``workspace``."""
    row = connection.execute(
        "SELECT trimmed_seq FROM logs WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    ).fetchone()
    return row is not None and row[0] > 0


def bounds(
    connection: sqlite3.Connection, workspace: str, session_id: str, since: int
) -> LogBounds:
    """The bounds of the session ``session_id``'s log in the workspace ``workspace``'s, for a
    frontend that saw the events up to ``since``."""
    (first,) = connection.execute(
        "SELECT min(seq) FROM events WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    ).fetchone()
    # Events forgotten count as another session's: a frontend may have seen them last.
    (others,) = connection.execute(
        """SELECT max(
            coalesce((SELECT max(seq) FROM events WHERE workspace_id = ?1 AND session_id != ?2),
                0),
            (SELECT forgotten_seq FROM workspaces WHERE id = ?1))""",
        (workspace, session_id),
    ).fetchone()
    # The last event trimmed was the session's too.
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


def forget_log(connection: sqlite3.Connection, workspace: str, session_id: str) -> None:
    """Delete the session ``session_id``'s events and its row in ``logs`` in the workspace
    ``workspace``, within the caller's transaction, raising the workspace's ``forgotten_seq`` to
    the highest deleted."""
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
        "DELETE FROM logs WHERE workspace_id = ? AND session_id = ?",
        (workspace, session_id),
    )
