import json
import sqlite3
from collections.abc import Sequence
from typing import Any

from pydantic import TypeAdapter, ValidationError

from orbit.agent.domain.finding_details import FindingDetail, KeptFinding, KeptProof
from orbit.agent.external.sqlite_proofs import UndecodableProof
from orbit.agent.external.sqlite_schema import transaction

_KEPT_PROOF = TypeAdapter(KeptProof)


def save(connection: sqlite3.Connection, workspace: str, details: Sequence[FindingDetail]) -> None:
    """Keep ``details`` in the workspace ``workspace``, each in place of the one kept of the same
    finding of its session, in one transaction."""
    with transaction(connection):
        connection.executemany(
            """INSERT INTO finding_details
                (workspace_id, session_id, review, task_id, finding, body, note)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (workspace_id, session_id, task_id, finding) DO UPDATE SET
                review = excluded.review, body = excluded.body, note = excluded.note""",
            [
                (
                    workspace,
                    detail.session_id,
                    detail.review,
                    detail.task_id,
                    detail.finding,
                    detail.body,
                    detail.note,
                )
                for detail in details
            ],
        )


def load(
    connection: sqlite3.Connection, workspace: str, session_id: str, task_id: str, finding: str
) -> KeptFinding | None:
    """The workspace ``workspace``'s detail of finding ``finding`` of task ``task_id`` of the
    session ``session_id`` with the newest proof of it, read without its hidden variant's files,
    if it keeps the detail. Raises :class:`UndecodableProof` if that proof's row isn't valid."""
    row = connection.execute(
        """SELECT review, body, note FROM finding_details
        WHERE workspace_id = ? AND session_id = ? AND task_id = ? AND finding = ?""",
        (workspace, session_id, task_id, finding),
    ).fetchone()
    if row is None:
        return None
    review, body, note = row
    detail = FindingDetail(session_id, str(review), task_id, finding, str(body), note)
    return KeptFinding(detail, _load_newest_proof(connection, workspace, detail))


def _load_newest_proof(
    connection: sqlite3.Connection, workspace: str, detail: FindingDetail
) -> KeptProof | None:
    row = connection.execute(
        """SELECT id, kind, files, command, output, state, hidden IS NOT NULL FROM finding_proofs
        WHERE workspace_id = ? AND session_id = ? AND review = ? AND finding = ?
        ORDER BY id DESC LIMIT 1""",
        (workspace, detail.session_id, detail.review, detail.finding),
    ).fetchone()
    return None if row is None else _decode_proof(row)


def _decode_proof(row: tuple[Any, ...]) -> KeptProof:
    proof_id, kind, files, command, output, state, hidden = row
    try:
        return _KEPT_PROOF.validate_python(
            {
                "kind": kind,
                "files": json.loads(files),
                "command": json.loads(command),
                "output": output,
                "state": state,
                "hidden": "with_hidden_variant" if hidden else "without_hidden_variant",
            }
        )
    except (json.JSONDecodeError, ValidationError) as error:
        raise UndecodableProof(int(proof_id), error) from error
