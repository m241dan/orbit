"""The ``task_pairs``, ``contracts`` and ``peer_messages`` tables in the SQLite database: pairs
of tasks, each version of their contracts and the messages their sides send, saved, read and
found, as functions over a connection, run by :mod:`sqlite_store` on its thread.

A pair is one row, keyed by its id, each side's workspace, session and task in columns of their
own; a contract one row per version, its files, services and steps as JSON; a message one row,
kept in the order it was sent, with when it was sent and a ``read`` flag set once its task has
read it. None belongs to a single workspace, so :func:`delete_of_workspace` deletes those with a
side in one by name."""

import json
import sqlite3
from collections.abc import Collection, Sequence
from typing import Any

from pydantic import TypeAdapter, ValidationError

from orbit.agent.domain.pairs import (
    Contract,
    IntegrationService,
    IntegrationStep,
    PeerMessage,
    TaskPair,
    TaskRef,
    VersionedPair,
)
from orbit.agent.external.sqlite_schema import transaction
from orbit.protocol import PairState

_PAIR_COLUMNS = (
    "id",
    "owner_workspace_id",
    "provider_workspace_id",
    "provider_session_id",
    "provider_task_id",
    "consumer_workspace_id",
    "consumer_session_id",
    "consumer_task_id",
    "contract_id",
    "state",
    "messages_used",
    "revisions_used",
)
# Updated in place, not replaced, so the row keeps the rowid the pairs are ordered by.
_UPDATE_PAIR = ", ".join(f"{column} = excluded.{column}" for column in _PAIR_COLUMNS[1:])
_CONTRACT_COLUMNS = ("id", "pair_id", "version", "text", "files", "services", "steps")
_MESSAGE_COLUMNS = (
    "id",
    "pair_id",
    "from_workspace_id",
    "from_session_id",
    "from_task_id",
    "to_workspace_id",
    "to_session_id",
    "to_task_id",
    "kind",
    "text",
    "sent_at",
)
_PAIR = TypeAdapter(TaskPair)
_CONTRACT = TypeAdapter(Contract)
_MESSAGE = TypeAdapter(PeerMessage)
_SERVICES = TypeAdapter(tuple[IntegrationService, ...])
_STEPS = TypeAdapter(tuple[IntegrationStep, ...])
# Each by its own index, task_pairs_owner, task_pairs_provider or task_pairs_consumer.
_OF_WORKSPACE = """SELECT id FROM task_pairs
    WHERE owner_workspace_id = :workspace OR provider_workspace_id = :workspace
    OR consumer_workspace_id = :workspace"""
# The latest version of each pair's contract, by the contracts' key.
_LATEST_VERSION = "(SELECT max(version) FROM contracts WHERE contracts.id = task_pairs.contract_id)"
# Each side found by its own index, task_pairs_provider or task_pairs_consumer.
_OF_TASK = """(provider_workspace_id = :workspace AND provider_session_id = :session
    AND provider_task_id = :task)
    OR (consumer_workspace_id = :workspace AND consumer_session_id = :session
    AND consumer_task_id = :task)"""


class UndecodablePair(Exception):
    """A saved pair, contract or peer message that isn't valid, as a corrupt row isn't: the
    message names it and says why."""

    def __init__(self, what: str, error: ValueError) -> None:
        super().__init__(f"{what} isn't a valid record: {error}")


def save_pair(connection: sqlite3.Connection, pair: TaskPair) -> None:
    """Save ``pair`` in ``connection``, in place of the pair of its id, if there is one, which
    keeps its place in the order first saved."""
    with transaction(connection):
        _write_pair(connection, pair)


def load_pair(connection: sqlite3.Connection, pair_id: str) -> TaskPair | None:
    """The pair ``pair_id`` in ``connection``, if there is one. Raises :class:`UndecodablePair`
    if its row isn't a valid pair."""
    row = connection.execute(_select_pairs("id = ?"), (pair_id,)).fetchone()
    return None if row is None else _decode_pair(row)


def find_pairs_of_workspace(
    connection: sqlite3.Connection, workspace_id: str, states: Collection[PairState] | None
) -> list[TaskPair]:
    """The pairs in ``connection`` with a side in, or owned by, the workspace ``workspace_id``,
    in ``states``, or in any state if none are given, in the order they were first saved.
    Raises :class:`UndecodablePair` if a row isn't a valid pair."""
    chosen = None if states is None else sorted(states)
    parameters = {"workspace": workspace_id} | {
        f"state{index}": state for index, state in enumerate(chosen or ())
    }
    rows = connection.execute(_select_pairs_of_workspace(chosen), parameters).fetchall()
    return [_decode_pair(row) for row in rows]


def find_versioned_pairs_of_workspace(
    connection: sqlite3.Connection, workspace_id: str
) -> list[VersionedPair]:
    """The pairs in ``connection`` with a side in, or owned by, the workspace ``workspace_id``,
    each with the latest version of its contract, in the order they were first saved, read in
    one query. Raises :class:`UndecodablePair` if a row isn't a valid pair."""
    rows = connection.execute(_select_versioned_pairs(), {"workspace": workspace_id}).fetchall()
    return [VersionedPair(_decode_pair(row[:-1]), row[-1]) for row in rows]


def find_pair_of_task(connection: sqlite3.Connection, task: TaskRef) -> TaskPair | None:
    """The pair in ``connection`` that ``task`` is a side of, if there is one, the first saved
    if there are more. Raises :class:`UndecodablePair` if its row isn't a valid pair."""
    row = connection.execute(
        _select_pairs(_OF_TASK) + " ORDER BY rowid",
        {"workspace": task.workspace_id, "session": task.session_id, "task": task.task_id},
    ).fetchone()
    return None if row is None else _decode_pair(row)


def save_contract(connection: sqlite3.Connection, contract: Contract) -> None:
    """Save ``contract`` in ``connection``, in place of the same version of its contract, if
    there is one."""
    with transaction(connection):
        _write_contract(connection, contract)


def save_counted_contract(
    connection: sqlite3.Connection, contract: Contract, pair: TaskPair
) -> None:
    """Save ``contract``, a new version, and ``pair``, the pair counting it, in ``connection`` in
    one transaction, so neither is kept without the other."""
    with transaction(connection):
        _write_contract(connection, contract)
        _write_pair(connection, pair)


def load_contract(
    connection: sqlite3.Connection, contract_id: str, version: int
) -> Contract | None:
    """The ``version`` of the contract ``contract_id`` in ``connection``, if there is one.
    Raises :class:`UndecodablePair` if its row isn't a valid contract."""
    row = connection.execute(
        f"SELECT {', '.join(_CONTRACT_COLUMNS)} FROM contracts WHERE id = ? AND version = ?",
        (contract_id, version),
    ).fetchone()
    return None if row is None else _decode_contract(row)


def load_latest_contract(connection: sqlite3.Connection, contract_id: str) -> Contract | None:
    """The latest version of the contract ``contract_id`` in ``connection``, if there is one.
    Raises :class:`UndecodablePair` if its row isn't a valid contract."""
    row = connection.execute(
        f"SELECT {', '.join(_CONTRACT_COLUMNS)} FROM contracts WHERE id = ?"
        " ORDER BY version DESC LIMIT 1",
        (contract_id,),
    ).fetchone()
    return None if row is None else _decode_contract(row)


def add_message(connection: sqlite3.Connection, message: PeerMessage) -> None:
    """Add ``message`` to ``connection``, unread, after those already sent."""
    with transaction(connection):
        _write_message(connection, message)


def add_counted_message(
    connection: sqlite3.Connection, message: PeerMessage, pair: TaskPair
) -> None:
    """Add ``message`` to ``connection``, unread, and save ``pair``, the pair counting it, in
    one transaction, so neither is kept without the other."""
    with transaction(connection):
        _write_message(connection, message)
        _write_pair(connection, pair)


def list_unread(connection: sqlite3.Connection, task: TaskRef) -> list[PeerMessage]:
    """The messages in ``connection`` to ``task`` it hasn't read, in the order they were sent.
    Raises :class:`UndecodablePair` if a row isn't a valid message."""
    rows = connection.execute(
        f"SELECT {', '.join(_MESSAGE_COLUMNS)} FROM peer_messages"
        " WHERE to_workspace_id = ? AND to_session_id = ? AND to_task_id = ? AND read = 0"
        " ORDER BY rowid",
        _write_side(task),
    ).fetchall()
    return [_decode_message(row) for row in rows]


def count_unread(connection: sqlite3.Connection, task: TaskRef) -> int:
    """How many messages in ``connection`` to ``task`` it hasn't read."""
    row = connection.execute(
        "SELECT COUNT(*) FROM peer_messages"
        " WHERE to_workspace_id = ? AND to_session_id = ? AND to_task_id = ? AND read = 0",
        _write_side(task),
    ).fetchone()
    return int(row[0])


def mark_read(connection: sqlite3.Connection, message_ids: list[str]) -> None:
    """Mark the messages ``message_ids`` in ``connection`` read, skipping those not there."""
    with transaction(connection):
        connection.executemany(
            "UPDATE peer_messages SET read = 1 WHERE id = ?",
            [(message_id,) for message_id in message_ids],
        )


def delete_of_workspace(connection: sqlite3.Connection, workspace_id: str) -> None:
    """Delete from ``connection`` the pairs with a side in, or owned by, the workspace
    ``workspace_id``, with their contracts and messages, in the transaction under way."""
    parameters = {"workspace": workspace_id}
    for table in ("contracts", "peer_messages"):
        connection.execute(f"DELETE FROM {table} WHERE pair_id IN ({_OF_WORKSPACE})", parameters)
    connection.execute(f"DELETE FROM task_pairs WHERE id IN ({_OF_WORKSPACE})", parameters)


def _write_pair(connection: sqlite3.Connection, pair: TaskPair) -> None:
    """Save ``pair`` in ``connection``, in the transaction under way."""
    connection.execute(
        f"INSERT INTO task_pairs ({', '.join(_PAIR_COLUMNS)})"
        f" VALUES ({', '.join('?' for _ in _PAIR_COLUMNS)})"
        f" ON CONFLICT(id) DO UPDATE SET {_UPDATE_PAIR}",
        (
            pair.id,
            pair.owner_workspace_id,
            *_write_side(pair.provider),
            *_write_side(pair.consumer),
            pair.contract_id,
            pair.state,
            pair.messages_used,
            pair.revisions_used,
        ),
    )


def _write_contract(connection: sqlite3.Connection, contract: Contract) -> None:
    """Save ``contract`` in ``connection``, in place of the same version of its contract, if
    there is one, in the transaction under way."""
    connection.execute(
        f"INSERT OR REPLACE INTO contracts ({', '.join(_CONTRACT_COLUMNS)})"
        f" VALUES ({', '.join('?' for _ in _CONTRACT_COLUMNS)})",
        (
            contract.id,
            contract.pair_id,
            contract.version,
            contract.text,
            json.dumps(dict(contract.files)),
            _SERVICES.dump_json(contract.services).decode(),
            _STEPS.dump_json(contract.steps).decode(),
        ),
    )


def _write_message(connection: sqlite3.Connection, message: PeerMessage) -> None:
    """Add ``message`` to ``connection``, unread, in the transaction under way."""
    connection.execute(
        f"INSERT INTO peer_messages ({', '.join(_MESSAGE_COLUMNS)})"
        f" VALUES ({', '.join('?' for _ in _MESSAGE_COLUMNS)})",
        (
            message.id,
            message.pair_id,
            *_write_side(message.from_task),
            *_write_side(message.to_task),
            message.kind,
            message.text,
            message.sent_at.isoformat(),
        ),
    )


def _select_pairs(where: str) -> str:
    """The query for the pairs ``where`` finds, by :data:`_PAIR_COLUMNS`."""
    return f"SELECT {', '.join(_PAIR_COLUMNS)} FROM task_pairs WHERE {where}"


def _select_pairs_of_workspace(states: Sequence[PairState] | None) -> str:
    """The query for the pairs of the workspace ``:workspace``, in the order first saved: in
    ``states``, bound as ``:state0`` onwards, or in any state if none are given."""
    in_states = (
        ""
        if states is None
        else f" AND state IN ({', '.join(f':state{index}' for index in range(len(states)))})"
    )
    return _select_pairs(f"id IN ({_OF_WORKSPACE}){in_states}") + " ORDER BY rowid"


def _select_versioned_pairs() -> str:
    """The query for the pairs of the workspace ``:workspace``, by :data:`_PAIR_COLUMNS`, each
    followed by the latest version of its contract, in the order first saved."""
    return (
        f"SELECT {', '.join(_PAIR_COLUMNS)}, {_LATEST_VERSION} FROM task_pairs"
        f" WHERE id IN ({_OF_WORKSPACE}) ORDER BY rowid"
    )


def _decode_pair(row: tuple[Any, ...]) -> TaskPair:
    """The pair ``row``, by :data:`_PAIR_COLUMNS`, holds. Raises :class:`UndecodablePair` if it
    isn't a valid pair."""
    values = dict(zip(_PAIR_COLUMNS, row, strict=True))
    fields = {
        "id": values["id"],
        "owner_workspace_id": values["owner_workspace_id"],
        "provider": _read_side(values, "provider"),
        "consumer": _read_side(values, "consumer"),
        "contract_id": values["contract_id"],
        "state": values["state"],
        "messages_used": values["messages_used"],
        "revisions_used": values["revisions_used"],
    }
    return _validate(_PAIR, fields, f"the pair {values['id']}")


def _decode_contract(row: tuple[Any, ...]) -> Contract:
    """The contract ``row``, by :data:`_CONTRACT_COLUMNS`, holds. Raises
    :class:`UndecodablePair` if it isn't a valid contract."""
    values = dict(zip(_CONTRACT_COLUMNS, row, strict=True))
    what = f"the contract {values['id']} version {values['version']}"
    try:
        structured = {
            column: json.loads(values[column]) for column in ("files", "services", "steps")
        }
    except json.JSONDecodeError as error:
        raise UndecodablePair(what, error) from error
    return _validate(_CONTRACT, values | structured, what)


def _decode_message(row: tuple[Any, ...]) -> PeerMessage:
    """The message ``row``, by :data:`_MESSAGE_COLUMNS`, holds. Raises
    :class:`UndecodablePair` if it isn't a valid message."""
    values = dict(zip(_MESSAGE_COLUMNS, row, strict=True))
    fields = {
        "id": values["id"],
        "pair_id": values["pair_id"],
        "from_task": _read_side(values, "from"),
        "to_task": _read_side(values, "to"),
        "kind": values["kind"],
        "text": values["text"],
        "sent_at": values["sent_at"],
    }
    return _validate(_MESSAGE, fields, f"the peer message {values['id']}")


def _read_side(values: dict[str, Any], prefix: str) -> dict[str, Any]:
    """The task ``values`` hold in the columns starting ``prefix``, as a :class:`TaskRef`'s
    fields."""
    return {
        "workspace_id": values[f"{prefix}_workspace_id"],
        "session_id": values[f"{prefix}_session_id"],
        "task_id": values[f"{prefix}_task_id"],
    }


def _write_side(task: TaskRef) -> tuple[str, str, str]:
    """The columns of ``task``, its workspace, session and task, in that order."""
    return (task.workspace_id, task.session_id, task.task_id)


def _validate[T](adapter: TypeAdapter[T], fields: dict[str, Any], what: str) -> T:
    """The value ``adapter`` makes of ``fields``. Raises :class:`UndecodablePair`, naming
    ``what`` it is, if they aren't valid."""
    try:
        return adapter.validate_python(fields)
    except ValidationError as error:
        raise UndecodablePair(what, error) from error
