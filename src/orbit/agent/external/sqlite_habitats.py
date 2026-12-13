"""The ``habitats`` table in the SQLite database: each workspace's habitat record, saved and
read, as functions over a connection, run by :mod:`sqlite_store` on its thread.

A record is one row, keyed by its workspace: its inputs, verify steps and allowed hosts as JSON
and its ``proven_at`` an ISO time in UTC. The proofs of its habitats go in ``habitat_proofs``
beside it, numbered in each workspace, their times ISO times in UTC, the newest
:data:`PROOFS_KEPT` of each kept."""

import json
import sqlite3
from typing import Any

from pydantic import TypeAdapter, ValidationError

from orbit.agent.domain.habitat_proofs import PROOFS_KEPT, HabitatProof
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.sqlite_usage import stored_time

_COLUMNS = (
    "workspace_id",
    "source",
    "dockerfile_path",
    "target",
    "base_digest",
    "habitat_digest",
    "slice_digest",
    "inputs",
    "verify",
    "allowed_hosts",
    "state",
    "built_at_commit",
    "proven_at",
    "last_failure",
)
_JSON_COLUMNS = frozenset({"inputs", "verify", "allowed_hosts"})
_RECORD = TypeAdapter(HabitatRecord)
_STEPS = TypeAdapter(tuple[VerificationStep, ...])


class UndecodableHabitat(Exception):
    """A saved habitat record that isn't valid, as a corrupt row isn't: the message names its
    workspace and says why."""

    def __init__(self, workspace_id: str, error: ValueError) -> None:
        super().__init__(
            f"the habitat of the workspace {workspace_id} isn't a valid record: {error}"
        )


def save(connection: sqlite3.Connection, record: HabitatRecord) -> None:
    """Save ``record`` in ``connection``, in place of its workspace's record, if there is
    one."""
    with transaction(connection):
        connection.execute(
            f"INSERT OR REPLACE INTO habitats ({', '.join(_COLUMNS)})"
            f" VALUES ({', '.join('?' for _ in _COLUMNS)})",
            _encode(record),
        )


def save_proof(connection: sqlite3.Connection, workspace_id: str, proof: HabitatProof) -> int:
    """Add ``proof`` to the workspace ``workspace_id``'s habitat proofs in ``connection``,
    numbered after its highest, dropping all but its newest :data:`PROOFS_KEPT`; returns its
    number."""
    with transaction(connection):
        (last,) = connection.execute(
            "SELECT coalesce(max(id), 0) FROM habitat_proofs WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
        proof_id = int(last) + 1
        connection.execute(
            """INSERT INTO habitat_proofs
            (workspace_id, id, digest, commit_id, started, finished, outcome, output)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                workspace_id,
                proof_id,
                proof.digest,
                proof.commit,
                stored_time(proof.started),
                stored_time(proof.finished),
                proof.outcome,
                proof.output,
            ),
        )
        connection.execute(
            "DELETE FROM habitat_proofs WHERE workspace_id = ? AND id <= ?",
            (workspace_id, proof_id - PROOFS_KEPT),
        )
    return proof_id


def load(connection: sqlite3.Connection, workspace_id: str) -> HabitatRecord | None:
    """The workspace ``workspace_id``'s habitat record in ``connection``, if there is one.
    Raises :class:`UndecodableHabitat` if its row isn't a valid record."""
    row = connection.execute(
        f"SELECT {', '.join(_COLUMNS)} FROM habitats WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    return None if row is None else _decode(workspace_id, dict(zip(_COLUMNS, row, strict=True)))


def _encode(record: HabitatRecord) -> tuple[str | None, ...]:
    """The row's values for ``record``, in the order of :data:`_COLUMNS`."""
    structured = {
        "inputs": json.dumps(dict(record.inputs)),
        "verify": _STEPS.dump_json(record.verify).decode(),
        "allowed_hosts": json.dumps(list(record.allowed_hosts)),
        "proven_at": None if record.proven_at is None else stored_time(record.proven_at),
    }
    return tuple(
        structured[column] if column in structured else getattr(record, column)
        for column in _COLUMNS
    )


def _decode(workspace_id: str, row: dict[str, Any]) -> HabitatRecord:
    """The habitat record of the workspace ``workspace_id`` that ``row``, by column, holds.
    Raises :class:`UndecodableHabitat` if it isn't a valid record."""
    try:
        fields = {
            column: json.loads(value) if column in _JSON_COLUMNS else value
            for column, value in row.items()
        }
        return _RECORD.validate_python(fields)
    except (json.JSONDecodeError, ValidationError) as error:
        raise UndecodableHabitat(workspace_id, error) from error
