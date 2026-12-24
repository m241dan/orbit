import logging
import sqlite3

from pydantic import ValidationError

from orbit.agent.external.sqlite_schema import transaction
from orbit.protocol.batches import BatchSummary

logger = logging.getLogger(__name__)


class UndecodableBatch(Exception):
    def __init__(self, name: str, error: ValidationError) -> None:
        super().__init__(f"the batch {name} isn't a valid record: {error}")


def save(connection: sqlite3.Connection, batch: BatchSummary) -> None:
    with transaction(connection):
        connection.execute(
            """INSERT INTO batches (name, record) VALUES (?, ?)
            ON CONFLICT (name) DO UPDATE SET record = excluded.record""",
            (batch.name, batch.model_dump_json()),
        )


def delete(connection: sqlite3.Connection, name: str) -> None:
    with transaction(connection):
        connection.execute("DELETE FROM batches WHERE name = ?", (name,))


def list_batches(connection: sqlite3.Connection) -> list[BatchSummary]:
    """The batches in ``connection`` in the order they were first saved; each row that isn't a valid
    summary is logged and left out."""
    rows = connection.execute("SELECT name, record FROM batches ORDER BY rowid").fetchall()
    decoded = [_decode_or_log(name, record) for name, record in rows]
    return [batch for batch in decoded if batch is not None]


def _decode_or_log(name: str, record: str) -> BatchSummary | None:
    try:
        return _decode(name, record)
    except UndecodableBatch as error:
        logger.warning("Skipped a batch that can't be read: %s", error)
        return None


def _decode(name: str, record: str) -> BatchSummary:
    try:
        return BatchSummary.model_validate_json(record, context={"wire": True})
    except ValidationError as error:
        raise UndecodableBatch(name, error) from error
