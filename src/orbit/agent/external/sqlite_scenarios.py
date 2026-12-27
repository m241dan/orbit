import json
import sqlite3
from typing import Any

from pydantic import TypeAdapter, ValidationError

from orbit.agent.domain.scenarios import Scenario, StoredScenario, name_scenario
from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.sqlite_usage import stored_time

_COLUMNS = (
    "session_id",
    "title",
    "sentence",
    "interface",
    "needs",
    "author",
    "at",
    "approval",
    "status",
    "files",
    "command",
    "fix_attempts",
    "write_attempts",
)
_JSON_COLUMNS = ("needs", "files", "command")
_CHANGEABLE = tuple(column for column in _COLUMNS if column != "session_id")
_SCENARIO = TypeAdapter(Scenario)


class UndecodableScenario(Exception):
    """A scenario row that isn't a valid scenario, named by its id and the fields that failed,
    with none of the row's values, so none of its files' text."""

    def __init__(self, scenario_id: int, reasons: str) -> None:
        super().__init__(
            f"the scenario {name_scenario(scenario_id)} isn't a valid scenario: {reasons}"
        )


def add(connection: sqlite3.Connection, workspace: str, scenario: Scenario) -> int:
    """Add ``scenario`` to the workspace ``workspace``'s scenarios, numbered after the highest it
    ever gave, so a deleted session's scenario's id isn't given again; returns its id."""
    with transaction(connection):
        connection.execute(
            """INSERT INTO scenario_counters (workspace_id, last_id) VALUES (?, 1)
            ON CONFLICT (workspace_id) DO UPDATE SET last_id = last_id + 1""",
            (workspace,),
        )
        (last,) = connection.execute(
            "SELECT last_id FROM scenario_counters WHERE workspace_id = ?", (workspace,)
        ).fetchone()
        scenario_id = int(last)
        connection.execute(
            f"INSERT INTO scenarios (workspace_id, id, {', '.join(_COLUMNS)})"
            f" VALUES (?, ?, {', '.join('?' for _ in _COLUMNS)})",
            (workspace, scenario_id, *_encode(scenario)),
        )
    return scenario_id


def update(connection: sqlite3.Connection, workspace: str, stored: StoredScenario) -> bool:
    """Replace the workspace ``workspace``'s scenario ``stored.id`` of ``stored``'s session with
    ``stored``; returns whether it had one."""
    values = dict(zip(_COLUMNS, _encode(stored.scenario), strict=True))
    with transaction(connection):
        cursor = connection.execute(
            f"UPDATE scenarios SET {', '.join(f'{column} = ?' for column in _CHANGEABLE)}"
            " WHERE workspace_id = ? AND id = ? AND session_id = ?",
            (
                *(values[column] for column in _CHANGEABLE),
                workspace,
                stored.id,
                stored.scenario.session_id,
            ),
        )
    return cursor.rowcount > 0


def load(connection: sqlite3.Connection, workspace: str, scenario_id: int) -> StoredScenario | None:
    """The workspace ``workspace``'s scenario ``scenario_id``, if it has one. Raises
    :class:`UndecodableScenario` if its row isn't a valid scenario."""
    row = connection.execute(
        f"SELECT id, {', '.join(_COLUMNS)} FROM scenarios WHERE workspace_id = ? AND id = ?",
        (workspace, scenario_id),
    ).fetchone()
    return None if row is None else _decode(row)


def list_session(
    connection: sqlite3.Connection, workspace: str, session_id: str
) -> tuple[StoredScenario, ...]:
    """The session ``session_id``'s scenarios in the workspace ``workspace``, oldest first.
    Raises :class:`UndecodableScenario` if a row isn't a valid scenario."""
    rows = connection.execute(
        f"SELECT id, {', '.join(_COLUMNS)} FROM scenarios"
        " WHERE workspace_id = ? AND session_id = ? ORDER BY id",
        (workspace, session_id),
    ).fetchall()
    return tuple(_decode(row) for row in rows)


def _encode(scenario: Scenario) -> tuple[str | int, ...]:
    return (
        scenario.session_id,
        scenario.title,
        scenario.sentence,
        scenario.interface,
        json.dumps(list(scenario.needs)),
        scenario.author,
        stored_time(scenario.at),
        scenario.approval,
        scenario.status,
        json.dumps(dict(scenario.files)),
        json.dumps(list(scenario.command)),
        scenario.fix_attempts,
        scenario.write_attempts,
    )


def _decode(row: tuple[Any, ...]) -> StoredScenario:
    scenario_id, *values = row
    fields = dict(zip(_COLUMNS, values, strict=True))
    decoded = {column: _load_json(scenario_id, column, fields[column]) for column in _JSON_COLUMNS}
    try:
        scenario = _SCENARIO.validate_python({**fields, **decoded})
    except ValidationError as error:
        raise UndecodableScenario(scenario_id, _word_validation_error(error)) from None
    return StoredScenario(id=int(scenario_id), scenario=scenario)


def _load_json(scenario_id: int, column: str, value: str) -> object:
    try:
        return json.loads(value)
    except json.JSONDecodeError, TypeError:
        raise UndecodableScenario(scenario_id, f"{column}: not JSON text") from None


def _word_validation_error(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(place) for place in failure['loc'])}: {failure['msg']}"
        for failure in error.errors(include_input=False, include_url=False)
    )
