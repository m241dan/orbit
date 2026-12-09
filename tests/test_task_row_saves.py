"""Saving a session's tasks in the SQLite store, each in a row of its own: a change to one task
writes that task's row alone, a task taken off loses its row, a failed save's changes are written
by the retry, and a session saved before tasks had rows reopens with every task."""

import json
from pathlib import Path

import pytest

from orbit.agent.application.keeper import Contents, NewSessions, Opened, SessionKeeper
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.sessions import FORMAT_VERSION, SessionRecord
from orbit.agent.external import sqlite_schema
from orbit.agent.external.sqlite_schema import MIGRATIONS
from orbit.agent.external.workspace_registry import register
from orbit.protocol import Settings, TaskSpec, Usage
from tests.agent_fakes import FakeHalt, Ticks
from tests.keeper_fakes import Published
from tests.store_views import WHEN, Opener, OwnView, database, open_view
from tests.task_clocks import NOW
from tests.task_rows_helpers import held_fields

SPEC = TaskSpec(prompt="Add the parser", settings=Settings(model="sonnet"))


def contents_of(board: TaskBoard) -> Contents:
    """What a session holding ``board``'s tasks, and nothing else, saves, with the changes to
    them since this was last asked."""
    return Contents(
        role_settings={},
        conversations={},
        tasks=board.tasks,
        reviews=None,
        spent=Usage(),
        last_task=board.last_id,
        changed=board.take_changes(),
    )


def keeper_of(store: OwnView, halt: FakeHalt | None = None, new_id: str = "s1") -> SessionKeeper:
    """A keeper saving a new session ``new_id`` in ``store``, its failures told to ``halt``."""
    new_sessions = NewSessions(Ticks(), lambda: new_id)
    return SessionKeeper(store, Published(), halt or FakeHalt(), new_sessions)


async def saved_board(store: OwnView, count: int) -> tuple[SessionKeeper, TaskBoard]:
    """A keeper, and the board of ``count`` tasks it saved in ``store``."""
    keeper, board = keeper_of(store), TaskBoard()
    for _ in range(count):
        board.add(SPEC)
    await keeper.save(lambda: contents_of(board))
    return keeper, board


def log_writes(state: Path) -> None:
    """Have the database in ``state`` log the id of each task whose row's task is written, in
    ``writes``: as the row is inserted, or its ``task`` column set."""
    with database(state) as connection:
        connection.execute("CREATE TABLE writes (task_id TEXT NOT NULL)")
        for name, event in (("insert", "INSERT"), ("update", "UPDATE OF task")):
            connection.execute(
                f"""CREATE TRIGGER logged_{name} AFTER {event} ON session_tasks
                BEGIN INSERT INTO writes VALUES (new.task_id); END"""
            )


def written(state: Path) -> list[str]:
    """The ids of the tasks whose rows' tasks were written since :func:`log_writes`, in turn."""
    with database(state) as connection:
        return [str(task_id) for (task_id,) in connection.execute("SELECT task_id FROM writes")]


def task_ids(state: Path) -> list[str]:
    """The ids of the session ``s1``'s task rows, in run order."""
    with database(state) as connection:
        rows = connection.execute(
            "SELECT task_id FROM session_tasks WHERE session_id = 's1' ORDER BY position"
        )
        return [str(task_id) for (task_id,) in rows]


async def test_a_change_to_one_task_writes_only_that_tasks_row(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 300)
    log_writes(state)
    board.set_attempt("120", 1, 3)
    await keeper.save(lambda: contents_of(board))
    assert written(state) == ["120"]
    loaded = await store.load("s1")
    assert isinstance(loaded, SessionRecord) and loaded.tasks == board.tasks


async def test_a_turns_usage_is_written_with_the_next_change(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 3)
    log_writes(state)
    board.add_usage("1", Usage(turns=1))
    board.set_status("3", "running", NOW)
    await keeper.save(lambda: contents_of(board))
    assert sorted(written(state)) == ["1", "3"]


async def test_removing_a_task_deletes_its_row(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 3)
    board.remove("2")
    await keeper.save(lambda: contents_of(board))
    assert task_ids(state) == ["1", "3"]
    loaded = await store.load("s1")
    assert isinstance(loaded, SessionRecord) and loaded.tasks == board.tasks


async def test_a_task_added_first_writes_its_row_alone_and_moves_the_others(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 3)
    before = await store.load("s1")
    log_writes(state)
    board.add_first(SPEC)
    await keeper.save(lambda: contents_of(board))
    assert written(state) == ["4"]
    assert task_ids(state) == ["4", "1", "2", "3"]
    reopened = await (await open_store(workspace)).load("s1")
    assert isinstance(before, SessionRecord) and isinstance(reopened, SessionRecord)
    assert reopened.tasks == (board.get("4"), *before.tasks)


async def test_a_task_taken_off_near_the_front_rewrites_no_other_task(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 3)
    log_writes(state)
    board.remove("1")
    await keeper.save(lambda: contents_of(board))
    assert written(state) == []
    loaded = await store.load("s1")
    assert task_ids(state) == ["2", "3"]
    assert isinstance(loaded, SessionRecord) and loaded.tasks == board.tasks


async def test_a_task_changed_and_moved_is_written_once_in_full(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 3)
    log_writes(state)
    board.set_status("2", "running", NOW)
    board.add_first(SPEC)
    await keeper.save(lambda: contents_of(board))
    assert sorted(written(state)) == ["2", "4"]
    loaded = await store.load("s1")
    assert isinstance(loaded, SessionRecord) and loaded.tasks == board.tasks


def fail_task_writes(state: Path) -> None:
    """Have the database in ``state`` refuse to write a task's row while ``failing`` has a
    row."""
    with database(state) as connection:
        connection.execute("CREATE TABLE failing (yes INTEGER)")
        connection.execute("INSERT INTO failing VALUES (1)")
        connection.execute(
            """CREATE TRIGGER refused BEFORE UPDATE ON session_tasks
            WHEN EXISTS (SELECT 1 FROM failing) BEGIN SELECT RAISE(ABORT, 'disk full'); END"""
        )


async def test_a_failed_save_followed_by_a_retry_saves_the_change_pending(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    halt = FakeHalt()
    keeper, board = keeper_of(store, halt), TaskBoard()
    board.add(SPEC)
    board.add(SPEC)
    await keeper.save(lambda: contents_of(board))
    fail_task_writes(state)
    board.set_status("1", "running", NOW)
    await keeper.save(lambda: contents_of(board))
    with database(state) as connection:
        connection.execute("DELETE FROM failing")
    board.set_attempt("2", 1, 3)
    assert await keeper.retry(lambda: contents_of(board)) is None
    loaded = await (await open_store(workspace)).load("s1")
    assert halt.failures and isinstance(loaded, SessionRecord)
    assert [(t.status, t.attempt) for t in loaded.tasks] == [("running", 0), ("pending", 1)]


async def test_a_failed_save_of_moved_rows_is_saved_by_the_retry(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 3)
    fail_task_writes(state)
    board.add_first(SPEC)
    await keeper.save(lambda: contents_of(board))
    with database(state) as connection:
        connection.execute("DELETE FROM failing")
    board.set_attempt("2", 1, 3)
    assert await keeper.retry(lambda: contents_of(board)) is None
    loaded = await (await open_store(workspace)).load("s1")
    assert isinstance(loaded, SessionRecord) and loaded.tasks == board.tasks


async def test_a_failed_save_leaves_the_session_as_last_saved(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, board = await saved_board(store, 2)
    before = await store.load("s1")
    fail_task_writes(state)
    board.remove("2")
    board.set_status("1", "running", NOW)
    keeper.rename("renamed")
    await keeper.save(lambda: contents_of(board))
    assert await store.load("s1") == before


def previous_format(record: SessionRecord) -> str:
    """``record`` as the previous format saved it, its tasks held in it."""
    return json.dumps(held_fields(record) | {"version": 33})


def with_tasks(count: int) -> SessionRecord:
    """The session ``s1`` holding ``count`` tasks."""
    board = TaskBoard()
    for _ in range(count):
        board.add(SPEC)
    return SessionRecord(
        id="s1", name="auth", created=WHEN, last_active=WHEN, tasks=board.tasks, last_task=count
    )


async def test_a_session_saved_in_the_previous_format_reopens_with_every_task(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute(
            "INSERT INTO sessions VALUES (?, 's1', 'auth', ?, ?)",
            (store.workspace_id, WHEN.isoformat(), previous_format(with_tasks(3))),
        )
    opened = await keeper_of(store, new_id="s0").open("s1", lambda record: None)
    assert isinstance(opened, Opened) and opened.record == with_tasks(3)
    assert await store.load("s1") == with_tasks(3)
    [listed] = await store.sessions()
    assert listed.record == with_tasks(3)


async def test_a_session_saved_in_the_previous_format_keeps_its_tasks_in_rows_once_saved(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute(
            "INSERT INTO sessions VALUES (?, 's1', 'auth', ?, ?)",
            (store.workspace_id, WHEN.isoformat(), previous_format(with_tasks(3))),
        )
    board = TaskBoard()
    keeper = keeper_of(store, new_id="s0")
    await keeper.open("s1", lambda record: board.restore(record.tasks, record.last_task))
    board.set_status("2", "completed", NOW)
    await keeper.save(lambda: contents_of(board))
    assert task_ids(state) == ["1", "2", "3"]
    reopened = await (await open_store(workspace)).load("s1")
    assert isinstance(reopened, SessionRecord) and reopened.tasks == board.tasks
    with database(state) as connection:
        (text,) = connection.execute("SELECT record FROM sessions").fetchone()
    assert "tasks" not in json.loads(text) and json.loads(text)["version"] == FORMAT_VERSION


async def test_a_database_from_before_task_rows_upgrades_with_its_sessions_tasks_intact(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", MIGRATIONS[:16])
        connection = sqlite_schema.open_database(state / "orbit.db")
        workspace_id = register(connection, workspace.resolve(), None).workspace_id
        connection.execute(
            "INSERT INTO sessions VALUES (?, 's1', 'auth', ?, ?)",
            (workspace_id, WHEN.isoformat(), previous_format(with_tasks(4))),
        )
        connection.close()
    view = await open_view(state, workspace)
    try:
        assert await view.load("s1") == with_tasks(4)
    finally:
        await view.close()


async def test_a_deleted_session_loses_its_tasks_rows(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    keeper, _ = await saved_board(store, 3)
    await keeper.close()
    await store.delete("s1")
    assert task_ids(state) == []


async def test_a_record_saved_whole_replaces_every_task_row(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(with_tasks(3))
    await store.save(with_tasks(1))
    assert task_ids(state) == ["1"]
    assert await store.load("s1") == with_tasks(1)


async def test_each_listed_session_holds_its_own_tasks(open_store: Opener, workspace: Path) -> None:
    store = await open_store(workspace)
    await store.save(with_tasks(2))
    await store.save(with_tasks(1).model_copy(update={"id": "s2"}))
    await store.save(SessionRecord(id="s3", name="empty", created=WHEN, last_active=WHEN))
    listed = {stored.id: stored.record for stored in await store.sessions()}
    tasks = {i: len(r.tasks) for i, r in listed.items() if isinstance(r, SessionRecord)}
    assert tasks == {"s1": 2, "s2": 1, "s3": 0}
