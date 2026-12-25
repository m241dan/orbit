import sqlite3

from orbit.agent.domain.sessions import SessionRecord, Unreadable
from orbit.agent.domain.task_rows import TaskRow, TaskRows
from orbit.agent.external import sqlite_log, sqlite_sessions
from orbit.protocol import TaskSpec, TaskState, TaskStatus
from tests.agent_fakes import by_count, notice, strip_sizes
from tests.store_views import record

WORKSPACE = "w1"


def task(task_id: str, status: TaskStatus = "pending") -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=f"Add {task_id}."), status=status)


def with_tasks(*tasks: TaskState) -> SessionRecord:
    return record().model_copy(update={"tasks": tasks})


def test_a_saved_session_loads_with_its_tasks_in_order(connection: sqlite3.Connection) -> None:
    saved = with_tasks(task("t1"), task("t2"))
    sqlite_sessions.save(connection, WORKSPACE, saved)
    assert sqlite_sessions.load(connection, WORKSPACE, "abc") == saved


def test_a_session_never_saved_loads_as_unreadable(connection: sqlite3.Connection) -> None:
    assert sqlite_sessions.load(connection, WORKSPACE, "abc") == Unreadable("it isn't saved")


def test_saving_without_changed_rows_replaces_every_task(connection: sqlite3.Connection) -> None:
    sqlite_sessions.save(connection, WORKSPACE, with_tasks(task("t1"), task("t2")))
    replaced = with_tasks(task("t3"))
    sqlite_sessions.save(connection, WORKSPACE, replaced)
    assert sqlite_sessions.load(connection, WORKSPACE, "abc") == replaced


def test_saving_changed_rows_writes_moves_and_removes_only_those(
    connection: sqlite3.Connection,
) -> None:
    sqlite_sessions.save(connection, WORKSPACE, with_tasks(task("t1"), task("t2"), task("t3")))
    changed = TaskRows(
        written={"t4": TaskRow(0, task("t4")), "t3": TaskRow(1, task("t3", "completed"))},
        moved={"t1": 2},
        removed=frozenset({"t2"}),
    )
    after = with_tasks(task("t4"), task("t3", "completed"), task("t1"))
    sqlite_sessions.save(connection, WORKSPACE, after, changed)
    assert sqlite_sessions.load(connection, WORKSPACE, "abc") == after


def test_listed_gives_each_session_by_id_with_its_tasks(connection: sqlite3.Connection) -> None:
    sqlite_sessions.save(
        connection, WORKSPACE, record("b").model_copy(update={"tasks": (task("t1"),)})
    )
    sqlite_sessions.save(connection, WORKSPACE, record("a"))
    listed = sqlite_sessions.list_sessions(connection, WORKSPACE)
    assert [(text.id, len(text.tasks)) for text in listed] == [("a", 0), ("b", 1)]
    assert [text.id for text in sqlite_sessions.list_sessions(connection, WORKSPACE, "b")] == ["b"]


def test_delete_removes_the_session_its_tasks_and_its_log(connection: sqlite3.Connection) -> None:
    sqlite_sessions.save(connection, WORKSPACE, with_tasks(task("t1")))
    sqlite_log.append(connection, WORKSPACE, "abc", [notice(1, "abc")])
    sqlite_sessions.delete(connection, WORKSPACE, "abc")
    assert sqlite_sessions.load(connection, WORKSPACE, "abc") == Unreadable("it isn't saved")
    assert connection.execute("SELECT count(*) FROM session_tasks").fetchone() == (0,)
    assert (
        strip_sizes(sqlite_log.read_recent_events(connection, WORKSPACE, "abc", by_count(10))) == []
    )
