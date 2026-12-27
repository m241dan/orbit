import json
import sqlite3
from collections.abc import Collection
from typing import Any

from pydantic import TypeAdapter, ValidationError

from orbit.agent.domain.proofs import (
    CARRIED_STATES,
    Proof,
    ProofFiling,
    ProofRecordState,
    StoredProof,
)
from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.sqlite_usage import stored_time

_COLUMNS = (
    "session_id",
    "review",
    "finding",
    "commit_id",
    "kind",
    "files",
    "command",
    "place",
    "note",
    "output",
    "state",
    "at",
    "task",
    "folder_command",
    "hidden",
)
_PROOF = TypeAdapter(Proof)


class UndecodableProof(Exception):
    def __init__(self, proof_id: int, error: ValueError) -> None:
        super().__init__(f"the finding proof {proof_id} isn't a valid proof: {error}")


def save(connection: sqlite3.Connection, workspace: str, proof: Proof) -> int:
    """Add ``proof`` to the workspace ``workspace``'s proofs, numbered after the highest it ever
    gave, so a deleted session's proof's id isn't given again; returns its id."""
    with transaction(connection):
        connection.execute(
            """INSERT INTO proof_counters (workspace_id, last_id) VALUES (?, 1)
            ON CONFLICT (workspace_id) DO UPDATE SET last_id = last_id + 1""",
            (workspace,),
        )
        (last,) = connection.execute(
            "SELECT last_id FROM proof_counters WHERE workspace_id = ?", (workspace,)
        ).fetchone()
        proof_id = int(last)
        connection.execute(
            f"INSERT INTO finding_proofs (workspace_id, id, {', '.join(_COLUMNS)})"
            f" VALUES (?, ?, {', '.join('?' for _ in _COLUMNS)})",
            (workspace, proof_id, *_encode(proof)),
        )
    return proof_id


def load_proof(connection: sqlite3.Connection, workspace: str, proof_id: int) -> StoredProof | None:
    """The workspace ``workspace``'s proof ``proof_id``, if it has one. Raises
    :class:`UndecodableProof` if its row isn't a valid proof."""
    row = connection.execute(
        f"SELECT id, {', '.join(_COLUMNS)} FROM finding_proofs WHERE workspace_id = ? AND id = ?",
        (workspace, proof_id),
    ).fetchone()
    return None if row is None else _decode(row)


def list_proofs(
    connection: sqlite3.Connection, workspace: str, session_id: str
) -> list[StoredProof]:
    """The session ``session_id``'s proofs in the workspace ``workspace``, oldest first. Raises
    :class:`UndecodableProof` if a row isn't a valid proof."""
    rows = connection.execute(
        f"SELECT id, {', '.join(_COLUMNS)} FROM finding_proofs"
        " WHERE workspace_id = ? AND session_id = ? ORDER BY id",
        (workspace, session_id),
    ).fetchall()
    return [_decode(row) for row in rows]


def set_state(
    connection: sqlite3.Connection, workspace: str, proof_id: int, state: ProofRecordState
) -> bool:
    with transaction(connection):
        cursor = connection.execute(
            "UPDATE finding_proofs SET state = ? WHERE workspace_id = ? AND id = ?",
            (state, workspace, proof_id),
        )
    return cursor.rowcount > 0


def give_task(connection: sqlite3.Connection, workspace: str, filing: ProofFiling) -> int:
    """Give the workspace ``workspace``'s confirmed proofs of ``filing``'s findings their task;
    returns how many it gave it."""
    named = sorted(filing.findings)
    with transaction(connection):
        cursor = connection.execute(
            "UPDATE finding_proofs SET task = ?"
            " WHERE workspace_id = ? AND session_id = ? AND review = ?"
            f" AND finding IN ({', '.join('?' for _ in named)}) AND state = 'confirmed'",
            (filing.task, workspace, filing.session_id, filing.batch, *named),
        )
    return cursor.rowcount


def list_task_proofs(
    connection: sqlite3.Connection, workspace: str, session_id: str, task_ids: Collection[str]
) -> list[StoredProof]:
    """The session ``session_id``'s proofs in the workspace ``workspace`` carried by one of
    ``task_ids``, oldest first. Raises :class:`UndecodableProof` if a row isn't a valid proof."""
    tasks = sorted(task_ids)
    states = sorted(CARRIED_STATES)
    rows = connection.execute(
        f"SELECT id, {', '.join(_COLUMNS)} FROM finding_proofs"
        " WHERE workspace_id = ? AND session_id = ?"
        f" AND task IN ({', '.join('?' for _ in tasks)})"
        f" AND state IN ({', '.join('?' for _ in states)}) ORDER BY id",
        (workspace, session_id, *tasks, *states),
    ).fetchall()
    return [_decode(row) for row in rows]


def _encode(proof: Proof) -> tuple[str | None, ...]:
    return (
        proof.session_id,
        proof.batch,
        proof.finding,
        proof.commit,
        proof.kind,
        json.dumps(dict(proof.files)),
        json.dumps(list(proof.command)),
        proof.place,
        proof.note,
        proof.output,
        proof.state,
        stored_time(proof.at),
        proof.task,
        None if proof.folder_command is None else json.dumps(list(proof.folder_command)),
        json.dumps(dict(proof.hidden)) if proof.hidden else None,
    )


def _decode(row: tuple[Any, ...]) -> StoredProof:
    proof_id, *values = row
    fields = dict(zip(_COLUMNS, values, strict=True))
    try:
        proof = _PROOF.validate_python(
            {
                **{
                    column: value
                    for column, value in fields.items()
                    if column not in ("commit_id", "review")
                },
                "commit": fields["commit_id"],
                "batch": fields["review"],
                "files": json.loads(fields["files"]),
                "command": json.loads(fields["command"]),
                "folder_command": _decode_command(fields["folder_command"]),
                "hidden": _decode_hidden(fields["hidden"]),
            }
        )
    except (json.JSONDecodeError, ValidationError) as error:
        raise UndecodableProof(proof_id, error) from error
    return StoredProof(id=int(proof_id), proof=proof)


def _decode_command(value: str | None) -> object:
    return None if value is None else json.loads(value)


def _decode_hidden(value: str | None) -> object:
    return {} if value is None else json.loads(value)
