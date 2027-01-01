import json
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from typing import Annotated, Any

from pydantic import Field, TypeAdapter, ValidationError

from orbit.agent.domain.scenario_history import (
    MAX_SCENARIO_STEPS,
    ScenarioStep,
    fold_step,
    is_repeated_run,
    list_taken_steps,
)
from orbit.agent.domain.scenario_runs import SCENARIO_SEED_BITS
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioVerdict,
    StoredScenario,
    UnrecordedRuns,
)
from orbit.agent.external.sqlite_schema import transaction
from orbit.agent.external.sqlite_usage import stored_time
from orbit.protocol.scenarios import name_scenario

_STATE_COLUMNS = (
    "session_id",
    "title",
    "sentence",
    "interface",
    "needs",
    "author",
    "at",
    "approval",
    "status",
    "fix_attempts",
    "write_attempts",
    "writing",
    "question",
    "listing",
    "unrecorded_count",
    "unrecorded_since",
    "unrecorded_reason",
    "without",
    "adds",
    "verdict_kind",
    "verdict_words",
    "stopped",
    "approved_by",
)
_UNRECORDED_COLUMNS = {
    "unrecorded_count": "count",
    "unrecorded_since": "since",
    "unrecorded_reason": "reason",
}
_VERDICT_COLUMNS = {"verdict_kind": "kind", "verdict_words": "words"}
_NESTED_COLUMNS = {**_UNRECORDED_COLUMNS, **_VERDICT_COLUMNS}
_FILE_COLUMNS = ("files", "command")
_CHANGEABLE = tuple(column for column in _STATE_COLUMNS if column != "session_id")
_SCENARIO_KEY = "workspace_id = ? AND id = ? AND session_id = ?"
_STATE_SELECT = f"id, {', '.join(_STATE_COLUMNS)}"
_SCENARIO = TypeAdapter(Scenario)
_FILES = TypeAdapter(dict[str, str])
_COMMAND = TypeAdapter(tuple[str, ...])
_SEED = TypeAdapter(Annotated[int, Field(ge=0, lt=2**SCENARIO_SEED_BITS)])
_NO_FILES = ScenarioFiles({}, ())
_STEP_COLUMNS = ("at", "kind", "task_id", "words", "count", "result")
_STEP_SELECT = ", ".join(_STEP_COLUMNS)
_HISTORY_KEY = "workspace_id = ? AND session_id = ? AND scenario_id = ?"
_STEP = TypeAdapter(ScenarioStep)


class UndecodableScenario(Exception):
    """A scenario row that isn't a valid scenario, named by its id and the fields that failed,
    with none of the row's values, so none of its files' text."""

    def __init__(self, scenario_id: int, reasons: str) -> None:
        super().__init__(
            f"the scenario {name_scenario(scenario_id)} isn't a valid scenario: {reasons}"
        )


def add(
    connection: sqlite3.Connection,
    workspace: str,
    scenario: Scenario,
    steps: Sequence[ScenarioStep],
) -> int:
    """Add ``scenario`` to the workspace ``workspace``'s scenarios, numbered after the highest it
    ever gave, so a deleted session's scenario's id isn't given again, with ``steps`` as the
    start of its history; returns its id."""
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
        columns = (*_STATE_COLUMNS, *_FILE_COLUMNS)
        connection.execute(
            f"INSERT INTO scenarios (workspace_id, id, {', '.join(columns)})"
            f" VALUES (?, ?, {', '.join('?' for _ in columns)})",
            (workspace, scenario_id, *_encode(scenario), *_encode_files(_NO_FILES)),
        )
        _write_steps(connection, (workspace, scenario.session_id, scenario_id), steps)
    return scenario_id


def update(connection: sqlite3.Connection, workspace: str, stored: StoredScenario) -> bool:
    """Set the state of the workspace ``workspace``'s scenario ``stored.id`` of ``stored``'s
    session to ``stored``'s, leaving its files and command as they are, and add the steps its
    change takes to its history; returns whether it had one."""
    return _set(connection, workspace, stored, {})


def update_many(
    connection: sqlite3.Connection, workspace: str, changed: Collection[StoredScenario]
) -> frozenset[int]:
    """Set the state of each of the workspace ``workspace``'s scenarios ``changed`` holds, of
    its session, to its state, and add the steps its change takes to its history, in one
    transaction that updates only those rows whose state changes, leaving their files and
    command as they are; returns the ids of those it had."""
    with transaction(connection):
        return frozenset(
            stored.id for stored in changed if _write_changed_state(connection, workspace, stored)
        )


def _write_changed_state(
    connection: sqlite3.Connection, workspace: str, stored: StoredScenario
) -> bool:
    had = _write_state_if_changed(connection, workspace, stored)
    if had:
        _write_steps(connection, _key_history(workspace, stored), list_taken_steps(stored))
    return had


def _write_state_if_changed(
    connection: sqlite3.Connection, workspace: str, stored: StoredScenario
) -> bool:
    state = dict(zip(_STATE_COLUMNS, _encode(stored.scenario), strict=True))
    values = [state[column] for column in _CHANGEABLE]
    key = (workspace, stored.id, stored.scenario.session_id)
    cursor = connection.execute(
        f"UPDATE scenarios SET {', '.join(f'{column} = ?' for column in _CHANGEABLE)}"
        f" WHERE {_SCENARIO_KEY} AND ({' OR '.join(f'{c} IS NOT ?' for c in _CHANGEABLE)})",
        (*values, *key, *values),
    )
    if cursor.rowcount > 0:
        return True
    found = connection.execute(f"SELECT 1 FROM scenarios WHERE {_SCENARIO_KEY}", key).fetchone()
    return found is not None


def save_files(
    connection: sqlite3.Connection,
    workspace: str,
    stored: StoredScenario,
    written: ScenarioFiles,
) -> bool:
    """Set the state of the workspace ``workspace``'s scenario ``stored.id`` of ``stored``'s
    session to ``stored``'s and its files and command to ``written``, and add the steps its
    change takes to its history, in one write; returns whether it had one."""
    file_values = dict(zip(_FILE_COLUMNS, _encode_files(written), strict=True))
    return _set(connection, workspace, stored, file_values)


def _set(
    connection: sqlite3.Connection,
    workspace: str,
    stored: StoredScenario,
    file_values: dict[str, str],
) -> bool:
    with transaction(connection):
        had = _write_state(connection, workspace, stored, file_values)
        if had:
            _write_steps(connection, _key_history(workspace, stored), list_taken_steps(stored))
        return had


def _write_state(
    connection: sqlite3.Connection,
    workspace: str,
    stored: StoredScenario,
    file_values: dict[str, str],
) -> bool:
    state = dict(zip(_STATE_COLUMNS, _encode(stored.scenario), strict=True))
    values = {**{column: state[column] for column in _CHANGEABLE}, **file_values}
    cursor = connection.execute(
        f"UPDATE scenarios SET {', '.join(f'{column} = ?' for column in values)}"
        f" WHERE {_SCENARIO_KEY}",
        (*values.values(), workspace, stored.id, stored.scenario.session_id),
    )
    return cursor.rowcount > 0


def add_steps(
    connection: sqlite3.Connection,
    workspace: str,
    scenario_id: int,
    steps: Sequence[ScenarioStep],
) -> bool:
    """Add ``steps`` to the history of the workspace ``workspace``'s scenario ``scenario_id``,
    in one transaction; returns whether it had the scenario."""
    with transaction(connection):
        found = connection.execute(
            "SELECT session_id FROM scenarios WHERE workspace_id = ? AND id = ?",
            (workspace, scenario_id),
        ).fetchone()
        if found is None:
            return False
        _write_steps(connection, (workspace, str(found[0]), scenario_id), steps)
        return True


def list_steps(
    connection: sqlite3.Connection, workspace: str, session_id: str, scenario_id: int
) -> tuple[ScenarioStep, ...]:
    """The history of the session ``session_id``'s scenario ``scenario_id`` in the workspace
    ``workspace``, oldest first. Raises :class:`UndecodableScenario` if a step's row isn't a
    valid step."""
    rows = connection.execute(
        f"SELECT {_STEP_SELECT} FROM scenario_history WHERE {_HISTORY_KEY} ORDER BY id",
        (workspace, session_id, scenario_id),
    ).fetchall()
    return tuple(_decode_step(scenario_id, tuple(row)) for row in rows)


type _HistoryKey = tuple[str, str, int]


def _key_history(workspace: str, stored: StoredScenario) -> _HistoryKey:
    return (workspace, stored.scenario.session_id, stored.id)


def _write_steps(
    connection: sqlite3.Connection, key: _HistoryKey, steps: Sequence[ScenarioStep]
) -> None:
    """Add ``steps`` to the history ``key`` names, each run repeating its last step folded into
    it, then drop all but its newest :data:`MAX_SCENARIO_STEPS`."""
    if not steps:
        return
    for step in steps:
        _write_step(connection, key, step)
    connection.execute(
        f"DELETE FROM scenario_history WHERE {_HISTORY_KEY} AND id <= ("
        f"SELECT id FROM scenario_history WHERE {_HISTORY_KEY}"
        " ORDER BY id DESC LIMIT 1 OFFSET ?)",
        (*key, *key, MAX_SCENARIO_STEPS),
    )


def _write_step(connection: sqlite3.Connection, key: _HistoryKey, step: ScenarioStep) -> None:
    row = connection.execute(
        f"SELECT id, {_STEP_SELECT} FROM scenario_history WHERE {_HISTORY_KEY}"
        " ORDER BY id DESC LIMIT 1",
        key,
    ).fetchone()
    last = None if row is None else _decode_step(key[2], tuple(row[1:]))
    if last is not None and is_repeated_run(last, step):
        folded = fold_step(last, step)
        connection.execute(
            "UPDATE scenario_history SET at = ?, count = ? WHERE id = ?",
            (stored_time(folded.at), folded.count, row[0]),
        )
        return
    connection.execute(
        "INSERT INTO scenario_history (workspace_id, session_id, scenario_id,"
        f" {_STEP_SELECT}) VALUES (?, ?, ?, {', '.join('?' for _ in _STEP_COLUMNS)})",
        (*key, *_encode_step(step)),
    )


def _encode_step(step: ScenarioStep) -> tuple[str | int | None, ...]:
    return (stored_time(step.at), step.kind, step.task_id, step.words, step.count, step.result)


def _decode_step(scenario_id: int, row: tuple[Any, ...]) -> ScenarioStep:
    return _validate(scenario_id, _STEP, dict(zip(_STEP_COLUMNS, row, strict=True)))


def save_outputs(
    connection: sqlite3.Connection, workspace: str, outputs: Mapping[int, LastRun | None]
) -> int:
    """Set the last output and seed of each of the workspace ``workspace``'s scenarios
    ``outputs`` names to its value, none to clear both, in one transaction that updates only the
    rows whose output or seed changes, leaving their state, files and command as they are;
    returns how many changed. A seed is kept as decimal text, as SQLite's integers stop short
    of 64 unsigned bits."""
    with transaction(connection):
        cursor = connection.executemany(
            "UPDATE scenarios SET last_output = ?, last_seed = ?"
            " WHERE workspace_id = ? AND id = ?"
            " AND (last_output IS NOT ? OR last_seed IS NOT ?)",
            [_encode_last_run(workspace, *saved) for saved in outputs.items()],
        )
    return cursor.rowcount


def _encode_last_run(
    workspace: str, scenario_id: int, last: LastRun | None
) -> tuple[str | int | None, ...]:
    output, seed = (None, None) if last is None else (last.output, str(last.seed))
    return (output, seed, workspace, scenario_id, output, seed)


def load(connection: sqlite3.Connection, workspace: str, scenario_id: int) -> LoadedScenario | None:
    """The workspace ``workspace``'s scenario ``scenario_id`` with its files, command, last
    output and last seed, if it has one. Raises :class:`UndecodableScenario` if its row isn't a
    valid scenario."""
    row = connection.execute(
        f"SELECT {_STATE_SELECT}, {', '.join(_FILE_COLUMNS)}, last_output, last_seed"
        " FROM scenarios WHERE workspace_id = ? AND id = ?",
        (workspace, scenario_id),
    ).fetchone()
    if row is None:
        return None
    *state, files, command, last_output, last_seed = row
    stored = _decode(tuple(state))
    written = _decode_files(stored.id, files, command)
    output = None if last_output is None else str(last_output)
    return LoadedScenario(stored, written, output, _decode_seed(stored.id, last_seed))


def _decode_seed(scenario_id: int, seed: str | None) -> int | None:
    return None if seed is None else _validate(scenario_id, _SEED, seed)


def read_commands(
    connection: sqlite3.Connection, workspace: str, scenario_ids: Collection[int]
) -> tuple[ScenarioCommand, ...]:
    """The state and command of each of the workspace ``workspace``'s scenarios
    ``scenario_ids`` that it has, by id, in one read that leaves their files unread. Raises
    :class:`UndecodableScenario` if a row's state or command isn't valid."""
    rows = connection.execute(
        f"SELECT {_STATE_SELECT}, command FROM scenarios"
        " WHERE workspace_id = ? AND id IN (SELECT value FROM json_each(?)) ORDER BY id",
        (workspace, json.dumps(sorted(scenario_ids))),
    ).fetchall()
    return tuple(_decode_command(tuple(row)) for row in rows)


def _decode_command(row: tuple[Any, ...]) -> ScenarioCommand:
    *state, command = row
    stored = _decode(tuple(state))
    return ScenarioCommand(stored, _decode_command_text(stored.id, command))


def list_session(
    connection: sqlite3.Connection, workspace: str, session_id: str
) -> tuple[StoredScenario, ...]:
    """The state of each of the session ``session_id``'s scenarios in the workspace
    ``workspace``, oldest first, without reading their files. Raises
    :class:`UndecodableScenario` if a row isn't a valid scenario."""
    rows = connection.execute(
        f"SELECT {_STATE_SELECT} FROM scenarios"
        " WHERE workspace_id = ? AND session_id = ? ORDER BY id",
        (workspace, session_id),
    ).fetchall()
    return tuple(_decode(row) for row in rows)


def _encode(scenario: Scenario) -> tuple[str | int | None, ...]:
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
        scenario.fix_attempts,
        scenario.write_attempts,
        scenario.writing,
        scenario.question,
        scenario.listing,
        *_encode_unrecorded(scenario.unrecorded),
        scenario.without,
        scenario.adds,
        *_encode_verdict(scenario.verdict),
        scenario.stopped,
        scenario.approved_by,
    )


def _encode_verdict(verdict: ScenarioVerdict | None) -> tuple[str | None, str | None]:
    return (None, None) if verdict is None else (verdict.kind, verdict.words)


def _encode_unrecorded(unrecorded: UnrecordedRuns | None) -> tuple[int | str | None, ...]:
    if unrecorded is None:
        return (None, None, None)
    return (unrecorded.count, stored_time(unrecorded.since), unrecorded.reason)


def _encode_files(written: ScenarioFiles) -> tuple[str, str]:
    return json.dumps(dict(written.files)), json.dumps(list(written.command))


def _decode(row: tuple[Any, ...]) -> StoredScenario:
    scenario_id, *values = row
    columns = dict(zip(_STATE_COLUMNS, values, strict=True))
    fields = {column: value for column, value in columns.items() if column not in _NESTED_COLUMNS}
    needs = _load_json(scenario_id, "needs", fields["needs"])
    nested = {
        "unrecorded": _collect(columns, _UNRECORDED_COLUMNS),
        "verdict": _collect(columns, _VERDICT_COLUMNS),
    }
    scenario = _validate(scenario_id, _SCENARIO, {**fields, "needs": needs, **nested})
    return StoredScenario(id=int(scenario_id), scenario=scenario)


def _collect(columns: Mapping[str, Any], nested: Mapping[str, str]) -> dict[str, Any] | None:
    """The fields ``nested`` names of a row by name, none when its first column is empty, as a
    row saved with none or before they were kept has it."""
    if columns[next(iter(nested))] is None:
        return None
    return {field: columns[column] for column, field in nested.items()}


def _decode_files(scenario_id: int, files: str, command: str) -> ScenarioFiles:
    decoded_files = _validate(scenario_id, _FILES, _load_json(scenario_id, "files", files))
    return ScenarioFiles(files=decoded_files, command=_decode_command_text(scenario_id, command))


def _decode_command_text(scenario_id: int, command: str) -> tuple[str, ...]:
    return _validate(scenario_id, _COMMAND, _load_json(scenario_id, "command", command))


def _validate[T](scenario_id: int, adapter: TypeAdapter[T], value: object) -> T:
    try:
        return adapter.validate_python(value)
    except ValidationError as error:
        raise UndecodableScenario(scenario_id, _word_validation_error(error)) from None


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
