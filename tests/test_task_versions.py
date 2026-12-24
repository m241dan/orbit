import json
import random
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest

from orbit.agent.external import sqlite_log
from orbit.agent.external.sqlite_schema import open_database
from orbit.agent.external.task_versions import join_list, split_list
from orbit.protocol import EventEnvelope, TasksChanged, TaskSpec, TaskState, Usage, encode
from tests.agent_fakes import notice

WORKSPACE = "w1"
KEY = (WORKSPACE, "a")


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(open_database(tmp_path / "orbit.db")) as opened:
        opened.execute(
            "INSERT INTO workspaces (id, path, name) VALUES (?, ?, ?)",
            (WORKSPACE, str(tmp_path), "project"),
        )
        yield opened


def task(task_id: str, prompt: str = "Add a flag") -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=prompt))


def listed(seq: int, *tasks: TaskState, session: str = "a") -> EventEnvelope:
    return EventEnvelope(seq=seq, session=session, payload=TasksChanged(tasks=tasks))


def append(connection: sqlite3.Connection, *envelopes: EventEnvelope, session: str = "a") -> int:
    return sqlite_log.append(connection, WORKSPACE, session, envelopes)[0]


def read(connection: sqlite3.Connection, session: str = "a") -> list[EventEnvelope]:
    return sqlite_log.after(connection, WORKSPACE, session, 0)


def list_versions(connection: sqlite3.Connection, session: str = "a") -> list[str]:
    rows = connection.execute(
        "SELECT json FROM task_versions WHERE session_id = ? ORDER BY id", (session,)
    )
    return [json.loads(text)["task"]["prompt"] for (text,) in rows]


def measure(connection: sqlite3.Connection) -> int:
    (events,) = connection.execute(
        """SELECT sum(length(CAST(json AS BLOB)) + coalesce(length(version_ids), 0))
        FROM events"""
    ).fetchone()
    (versions,) = connection.execute(
        "SELECT coalesce(sum(length(CAST(json AS BLOB))), 0) FROM task_versions"
    ).fetchone()
    return int(events + versions)


def edit(drawn: random.Random, tasks: list[TaskState]) -> list[TaskState]:
    at = drawn.randrange(len(tasks))
    changed = task(tasks[at].id, drawn.choice(("Añade", "“q”\n", '"tasks":[]', "x")))
    return [*tasks[:at], changed, *tasks[at + 1 :]]


CHANGES: tuple[Callable[[random.Random, list[TaskState]], list[TaskState]], ...] = (
    edit,
    lambda drawn, tasks: drawn.sample(tasks, len(tasks)),
    lambda drawn, tasks: tasks[1:] or tasks,
    lambda drawn, tasks: [*tasks, task(f"n{drawn.random()}")],
)


def test_lists_read_back_as_logged_through_any_run_of_changes(
    connection: sqlite3.Connection,
) -> None:
    drawn = random.Random(7)
    tasks = [task(str(number)) for number in range(8)]
    logged = []
    for seq in range(1, 60):
        tasks = drawn.choice(CHANGES)(drawn, tasks)
        logged.append(listed(seq, *tasks))
    append(connection, *logged)
    assert [encode(each) for each in read(connection)] == [encode(each) for each in logged]


def test_a_version_is_kept_once_however_many_lists_hold_it(connection: sqlite3.Connection) -> None:
    first, second, edited = task("1", "one"), task("2", "two"), task("2", "two, better")
    append(connection, listed(1, first, second), listed(2, second, first))
    append(connection, listed(3, first, edited), listed(4, first, second))
    assert list_versions(connection) == ["one", "two", "two, better"]


def test_the_logs_size_counts_a_version_once(connection: sqlite3.Connection) -> None:
    append(connection, listed(1, task("1", "ñ")), listed(2, task("1", "ñ")), notice(3))
    assert sqlite_log.log_size(connection, WORKSPACE) == measure(connection)


def test_an_empty_list_reads_back_empty(connection: sqlite3.Connection) -> None:
    append(connection, listed(1))
    assert read(connection) == [listed(1)]


def test_a_list_whose_seq_the_log_holds_adds_nothing(connection: sqlite3.Connection) -> None:
    append(connection, listed(1, task("1", "one")))
    assert append(connection, listed(1, task("1", "again"))) == 0
    assert list_versions(connection) == ["one"]


def test_a_list_an_older_orbit_stored_whole_reads_beside_new_ones(
    connection: sqlite3.Connection,
) -> None:
    old, new = listed(1, task("1")), listed(2, task("1"))
    text = encode(old)
    connection.execute(
        "INSERT INTO events (workspace_id, session_id, seq, type, json, size)"
        " VALUES (?, ?, 1, 'tasks_changed', ?, ?)",
        (*KEY, text, len(text)),
    )
    append(connection, new)
    assert read(connection) == [old, new]


def test_a_failing_append_keeps_neither_the_event_nor_its_versions(
    connection: sqlite3.Connection,
) -> None:
    connection.execute(
        """CREATE TRIGGER full BEFORE UPDATE OF version_ids ON events
        BEGIN SELECT RAISE(ABORT, 'disk full'); END"""
    )
    with pytest.raises(sqlite3.Error, match="disk full"):
        append(connection, listed(1, task("1")))
    assert read(connection) == [] and list_versions(connection) == []


def test_a_list_missing_a_version_fails_the_read_naming_its_seq(
    connection: sqlite3.Connection,
) -> None:
    append(connection, listed(4, task("1", "one"), task("2", "two")))
    connection.execute("DELETE FROM task_versions WHERE json LIKE '%two%'")
    with pytest.raises(sqlite_log.UndecodableEvent, match="1 of its tasks' versions") as raised:
        read(connection)
    assert raised.value.seq == 4


def test_trimming_drops_only_the_versions_no_list_left_holds(
    connection: sqlite3.Connection,
) -> None:
    kept, dropped = task("1", "kept"), task("2", "dropped")
    append(connection, listed(1, kept, dropped), listed(2, kept))
    sqlite_log.trim(connection, *KEY, 1, 1)
    assert read(connection) == [listed(2, kept)]
    assert list_versions(connection) == ["kept"]
    assert sqlite_log.log_size(connection, WORKSPACE) == measure(connection)


def test_a_log_its_versions_take_over_the_limit_is_trimmed(
    connection: sqlite3.Connection,
) -> None:
    first, second = task("1", "x" * 600), task("2", "y" * 600)
    append(connection, listed(1, first), listed(2, first, second))
    sqlite_log.trim(connection, *KEY, 1_000, 900)
    assert read(connection) == [listed(2, first, second)]
    assert sqlite_log.trimmed(connection, *KEY)


def test_trimming_stops_once_the_versions_only_older_lists_hold_are_gone(
    connection: sqlite3.Connection,
) -> None:
    old, kept = task("1", "x" * 2_000), task("2", "y" * 600)
    append(connection, listed(1, old), listed(2, kept), listed(3, kept), notice(4))
    sqlite_log.trim(connection, *KEY, 2_500, 2_000)
    assert read(connection) == [listed(2, kept), listed(3, kept), notice(4)]
    assert sqlite_log.log_size(connection, WORKSPACE) == measure(connection)


def test_forgetting_a_log_drops_its_versions_and_no_other_sessions(
    connection: sqlite3.Connection,
) -> None:
    append(connection, listed(1, task("1", "one")))
    append(connection, listed(2, task("1", "one"), session="b"), session="b")
    sqlite_log.forget_log(connection, *KEY)
    assert list_versions(connection) == []
    assert read(connection, "b") == [listed(2, task("1", "one"), session="b")]


def test_a_split_list_joins_into_the_encoding_of_a_task_with_every_field_set() -> None:
    whole = TaskState(
        id="7",
        task=TaskSpec(prompt='"tasks":[]\n“ñ”', skills=("python",)),
        status="completed",
        reason="Done",
        usage=Usage(input_tokens=3, cost_usd=1e-7),
        brief=True,
    )
    envelope = EventEnvelope(
        seq=1, session="a", traceparent="t", payload=TasksChanged(tasks=(whole, task("8")))
    )
    split = split_list(envelope, TasksChanged(tasks=(whole, task("8"))))
    assert len(split.tasks) == 2
    assert join_list(split) == encode(envelope)
