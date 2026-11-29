"""The ``batches`` table in the SQLite database: the batches the server keeps, saved, read and
listed and deleted, as functions over a connection, run by :mod:`sqlite_store` on its thread.

Each row holds one batch's :class:`BatchSummary` as JSON, under its name; a batch saved again
keeps its place, so they list in the order they were first saved. Listing skips a row that
isn't a valid summary, logging it, so one bad row doesn't hide the others."""

import logging
import sqlite3

from pydantic import ValidationError

from orbit.agent.external.sqlite_schema import transaction
from orbit.protocol.batches import BatchSummary

logger = logging.getLogger(__name__)


class UndecodableBatch(Exception):
    """A saved batch whose JSON isn't a valid summary, as a corrupt row isn't: the message
    names it and says why."""

    def __init__(self, name: str, error: ValidationError) -> None:
        super().__init__(f"the batch {name} isn't a valid record: {error}")


def save(connection: sqlite3.Connection, batch: BatchSummary) -> None:
    """Save ``batch`` in ``connection``, in place of the batch of its name, if there is one."""
    with transaction(connection):
        connection.execute(
            """INSERT INTO batches (name, record) VALUES (?, ?)
            ON CONFLICT (name) DO UPDATE SET record = excluded.record""",
            (batch.name, batch.model_dump_json()),
        )


def delete(connection: sqlite3.Connection, name: str) -> None:
    """Delete the batch named ``name`` from ``connection``, if there is one."""
    with transaction(connection):
        connection.execute("DELETE FROM batches WHERE name = ?", (name,))


def load(connection: sqlite3.Connection, name: str) -> BatchSummary | None:
    """The batch named ``name`` in ``connection``, if there is one."""
    row = connection.execute("SELECT record FROM batches WHERE name = ?", (name,)).fetchone()
    return None if row is None else _decode(name, row[0])


def listed(connection: sqlite3.Connection) -> list[BatchSummary]:
    """The batches in ``connection`` that are valid summaries, in the order they were first
    saved; each row that isn't is logged and left out, as a newer orbit's or a corrupt one."""
    rows = connection.execute("SELECT name, record FROM batches ORDER BY rowid").fetchall()
    decoded = [_decode_or_log(name, record) for name, record in rows]
    return [batch for batch in decoded if batch is not None]


def _decode_or_log(name: str, record: str) -> BatchSummary | None:
    """The batch ``name`` the JSON ``record`` holds; none, logged, if it isn't a valid
    summary."""
    try:
        return _decode(name, record)
    except UndecodableBatch as error:
        logger.warning("Skipped a batch that can't be read: %s", error)
        return None


def _decode(name: str, record: str) -> BatchSummary:
    """The batch ``name`` the JSON ``record`` holds, dropping the fields a newer orbit added.
    Raises :class:`UndecodableBatch` if it isn't a valid summary."""
    try:
        return BatchSummary.model_validate_json(record, context={"wire": True})
    except ValidationError as error:
        raise UndecodableBatch(name, error) from error
