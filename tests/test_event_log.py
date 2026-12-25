import logging
import sqlite3
from collections.abc import Awaitable, Callable
from functools import reduce
from pathlib import Path

import pytest

from orbit.agent.application.ports import EventLog, ReadFailed, StorageFailed
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.replay import LogBounds, LogPage, can_replay
from orbit.agent.external import sqlite_log, sqlite_schema
from orbit.agent.external.workspace_registry import register
from orbit.protocol import (
    EventEnvelope,
    TaskListChanged,
    TasksChanged,
    TaskSpec,
    TaskState,
    apply_list_change,
    decode_event,
    encode,
)
from tests.agent_fakes import by_count, notice, strip_page_sizes, strip_sizes
from tests.store_views import Opener, OwnView, big, database, record
from tests.task_clocks import NOW


def logged(state: Path) -> list[tuple[str, int, str, str, int]]:
    with database(state) as connection:
        rows = connection.execute(
            "SELECT session_id, seq, type, json, size FROM events ORDER BY session_id, seq"
        )
        return list(rows)


async def test_the_sqlite_store_is_an_event_log(open_store: Opener, workspace: Path) -> None:
    log: EventLog = await open_store(workspace)
    assert log.max_seq() == 0


async def test_appended_events_are_kept_with_their_type_json_and_size_in_bytes(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    tasks = EventEnvelope(seq=2, session="abc", payload=TasksChanged(tasks=()))
    await store.append("abc", [notice(1, message="café"), tasks])

    rows = logged(state)
    assert [(session, seq, kind) for session, seq, kind, _, _ in rows] == [
        ("abc", 1, "notice"),
        ("abc", 2, "tasks_changed"),
    ]
    assert [decode_event(text) for _, _, _, text, _ in rows] == [notice(1, message="café"), tasks]
    noted, listed = (len(text.encode()) for _, _, _, text, _ in rows)
    assert [size for *_, size in rows] == [noted, listed + len("[]")]
    assert rows[0][4] == len(rows[0][3]) + 1


async def test_the_highest_seq_is_read_at_open_from_every_workspace_and_counts_appends(
    open_store: Opener, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    other = await open_store(other_workspace)
    await other.append("abc", [notice(40), notice(41)])
    store = await open_store(workspace)
    assert store.max_seq() == 41
    await store.append("abc", [notice(45)])
    assert store.max_seq() == 45


async def test_the_latest_seq_is_read_again_counting_what_another_orbit_logged_since(
    open_store: Opener, workspace: Path
) -> None:
    store, other = await open_store(workspace), await open_store(workspace)
    await other.append("abc", [notice(50)])
    assert store.max_seq() == 0

    assert await store.latest_seq() == 50
    assert store.max_seq() == 50


async def test_the_latest_seq_never_counts_down_from_the_highest_appended(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(7)])
    with database(state) as connection:
        connection.execute("DELETE FROM events")

    assert await store.latest_seq() == 7


async def test_a_latest_seq_that_cant_be_read_raises_naming_the_database(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute("DROP TABLE high_water")

    match = r"Couldn't read the latest seq from .*orbit\.db: no such table: high_water"
    with pytest.raises(ReadFailed, match=match):
        await store.latest_seq()


async def test_deleting_a_session_deletes_its_events_and_no_others(
    open_store: Opener, state: Path, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    store, other = await open_store(workspace), await open_store(other_workspace)
    await store.append("abc", [notice(1)])
    await store.append("def", [notice(2, "def")])
    await other.append("abc", [notice(3)])
    await store.delete("abc")

    assert [(session, seq) for session, seq, *_ in logged(state)] == [("abc", 3), ("def", 2)]


async def test_an_append_that_fails_part_way_is_rolled_back_whole(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(2)])
    with database(state) as connection:
        connection.execute(
            """CREATE TRIGGER no_fourth BEFORE INSERT ON events WHEN NEW.seq = 4
            BEGIN SELECT RAISE(ABORT, 'no'); END"""
        )
    with pytest.raises(StorageFailed, match=r"save the events of the session abc to .*orbit\.db"):
        await store.append("abc", [notice(1), notice(3), notice(4)])
    assert [seq for _, seq, *_ in logged(state)] == [2]
    assert store.max_seq() == 2


async def test_a_delete_that_fails_keeps_the_sessions_events(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    await store.append("abc", [notice(1)])
    with database(state) as connection:
        connection.execute(
            "CREATE TRIGGER refuse BEFORE DELETE ON sessions BEGIN SELECT RAISE(FAIL, 'no'); END"
        )
    with pytest.raises(StorageFailed, match="Couldn't delete the session abc"):
        await store.delete("abc")
    assert [seq for _, seq, *_ in logged(state)] == [1]
    assert await store.load("abc") == record()


async def test_a_closed_store_refuses_to_append(open_store: Opener, workspace: Path) -> None:
    store = await open_store(workspace)
    await store.close()
    with pytest.raises(StorageFailed, match="the store is closed"):
        await store.append("abc", [notice(1)])


async def test_appending_under_an_id_that_isnt_a_plain_file_name_is_refused(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    with pytest.raises(ValueError, match="Not a session id"):
        await store.append("../abc", [notice(1)])


async def test_a_new_database_gets_the_events_table(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    await open_store(workspace)
    with database(state) as connection:
        columns = connection.execute("SELECT name FROM pragma_table_info('events')").fetchall()
        with pytest.raises(sqlite3.IntegrityError):
            for _ in range(2):
                connection.execute(
                    "INSERT INTO events VALUES "
                    "((SELECT id FROM workspaces), 'a', 1, 't', '{}', 2, NULL)"
                )
    assert [name for (name,) in columns] == [
        "workspace_id",
        "session_id",
        "seq",
        "type",
        "json",
        "size",
        "version_ids",
    ]


async def test_an_append_that_cant_start_is_refused(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    monkeypatch.setattr(sqlite_schema, "BUSY_TIMEOUT", 0.05)
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute("BEGIN IMMEDIATE")
        with pytest.raises(StorageFailed, match="database is locked"):
            await store.append("abc", [notice(1)])
        connection.execute("ROLLBACK")
    assert logged(state) == []


async def test_recent_events_are_a_sessions_last_ones_oldest_first(
    open_store: Opener, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    store, other = await open_store(workspace), await open_store(other_workspace)
    await store.append("abc", [notice(seq) for seq in (1, 2, 4, 5)])
    await store.append("def", [notice(3, "def")])
    await other.append("abc", [notice(6)])

    assert strip_sizes(await store.read_recent_events("abc", by_count(3))) == [
        notice(2),
        notice(4),
        notice(5),
    ]
    assert strip_sizes(await store.read_recent_events("abc", by_count(10))) == [
        notice(seq) for seq in (1, 2, 4, 5)
    ]
    assert strip_sizes(await store.read_recent_events("ghi", by_count(10))) == []


async def test_recent_events_of_types_this_orbit_doesnt_know_are_left_out(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2)])
    with database(state) as connection:
        connection.execute(
            "UPDATE events SET json = replace(json, '\"notice\"', '\"later\"') WHERE seq = 1"
        )

    assert strip_sizes(await store.read_recent_events("abc", by_count(10))) == [notice(2)]


type Read = Callable[[OwnView], Awaitable[object]]


@pytest.mark.parametrize(
    "read",
    [
        lambda store: store.read_recent_events("abc", by_count(10)),
        lambda store: store.read_events_before("abc", 3, by_count(10)),
        lambda store: store.read_events_after("abc", 0),
    ],
)
@pytest.mark.parametrize(
    "json", ["{oops", '{"seq": 2, "session": "abc", "payload": {"type": "notice"}}']
)
async def test_events_with_a_row_that_isnt_a_valid_envelope_cant_be_read(
    open_store: Opener, state: Path, workspace: Path, read: Read, json: str
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2), notice(3)])
    with database(state) as connection:
        connection.execute("UPDATE events SET json = ? WHERE seq = 2", (json,))

    match = (
        r"Couldn't read the events of the session abc from .*orbit\.db: event 2 isn't a valid"
        r" envelope: "
    )
    with pytest.raises(ReadFailed, match=match):
        await read(store)


async def test_recent_events_that_cant_be_read_raise_naming_the_database(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1)])
    await store.close()

    match = r"Couldn't read the events of the session abc from .*orbit\.db: the store is closed"
    with pytest.raises(ReadFailed, match=match):
        strip_sizes(await store.read_recent_events("abc", by_count(10)))


async def test_recent_events_under_an_id_that_isnt_a_plain_file_name_are_refused(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    with pytest.raises(ValueError, match="Not a session id"):
        strip_sizes(await store.read_recent_events("../abc", by_count(10)))


async def test_events_before_a_seq_are_the_latest_before_it_oldest_first_and_whether_more_remain(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(seq) for seq in range(1, 1201)])
    await store.append("def", [notice(1201, "def")])

    assert strip_page_sizes(await store.read_events_before("abc", 1201, by_count(500))) == LogPage(
        tuple(notice(s) for s in range(701, 1201)), 701
    )
    assert strip_page_sizes(await store.read_events_before("abc", 701, by_count(500))) == LogPage(
        tuple(notice(s) for s in range(201, 701)), 201
    )
    assert strip_page_sizes(await store.read_events_before("abc", 201, by_count(500))) == LogPage(
        tuple(notice(s) for s in range(1, 201))
    )
    assert strip_page_sizes(await store.read_events_before("abc", 201, by_count(200))) == LogPage(
        tuple(notice(s) for s in range(1, 201))
    )
    assert strip_page_sizes(await store.read_events_before("abc", 1, by_count(500))) == LogPage(())
    assert strip_page_sizes(await store.read_events_before("ghi", 10, by_count(500))) == LogPage(())


async def test_events_before_a_seq_of_types_this_orbit_doesnt_know_are_left_out(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2), notice(3)])
    with database(state) as connection:
        connection.execute(
            "UPDATE events SET json = replace(json, '\"notice\"', '\"later\"') WHERE seq = 2"
        )

    assert strip_page_sizes(await store.read_events_before("abc", 4, by_count(2))) == LogPage(
        (notice(3),), 2
    )


async def test_events_before_a_seq_that_cant_be_read_raise_naming_the_database(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1)])
    await store.close()

    match = r"Couldn't read the events of the session abc from .*orbit\.db: "
    with pytest.raises(ReadFailed, match=match):
        strip_page_sizes(await store.read_events_before("abc", 10, by_count(10)))


async def test_events_before_a_seq_under_an_id_that_isnt_a_plain_file_name_are_refused(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    with pytest.raises(ValueError, match="Not a session id"):
        strip_page_sizes(await store.read_events_before("../abc", 10, by_count(10)))


async def test_events_after_a_seq_are_the_sessions_later_ones_oldest_first(
    open_store: Opener, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    store, other = await open_store(workspace), await open_store(other_workspace)
    await store.append("abc", [notice(seq) for seq in (1, 2, 4, 5)])
    await store.append("def", [notice(3, "def")])
    await other.append("abc", [notice(6)])

    assert await store.read_events_after("abc", 1) == [notice(2), notice(4), notice(5)]
    assert await store.read_events_after("abc", 5) == []
    assert await store.read_events_after("ghi", 0) == []


def listed_on(board: TaskBoard, seq: int) -> EventEnvelope:
    return EventEnvelope(seq=seq, session="abc", payload=board.take_list_change())


def board_changes() -> list[EventEnvelope]:
    board = TaskBoard()
    first = [board.add(TaskSpec(prompt=f"task {number}")) for number in range(4)]
    envelopes = [listed_on(board, 1)]
    board.finish(first[1], "completed", NOW)
    envelopes.append(listed_on(board, 2))
    board.remove(first[0])
    envelopes.append(listed_on(board, 3))
    board.add_first(TaskSpec(prompt="first"))
    envelopes.append(listed_on(board, 4))
    drafts = [board.add_draft(TaskSpec(prompt=f"draft {n}"), "planner") for n in range(2)]
    board.move_draft(drafts[1], drafts[0], "planner")
    envelopes.append(listed_on(board, 5))
    return envelopes


def applied(tasks: tuple[TaskState, ...], envelopes: list[EventEnvelope]) -> tuple[TaskState, ...]:
    changes = [e.payload for e in envelopes if isinstance(e.payload, TaskListChanged)]
    assert len(changes) == len(envelopes)
    return reduce(apply_list_change, changes, tasks)


def lists_after(envelopes: list[EventEnvelope], seq: int) -> tuple[TaskState, ...]:
    return applied((), [e for e in envelopes if e.seq <= seq])


async def test_a_list_change_is_logged_as_it_is_without_keeping_task_versions(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    [change, *_] = board_changes()
    await store.append("abc", [change])

    with database(state) as connection:
        (version_ids,) = connection.execute("SELECT version_ids FROM events").fetchone()
        (versions,) = connection.execute("SELECT count(*) FROM task_versions").fetchone()
    [(_, _, kind, text, size)] = logged(state)
    assert (kind, text, size, version_ids, versions) == (
        "task_list_changed",
        encode(change),
        len(text.encode()),
        None,
        0,
    )


async def test_list_changes_read_after_any_seq_rebuild_the_list_from_that_point(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    envelopes = board_changes()
    await store.append("abc", envelopes)
    final = lists_after(envelopes, len(envelopes))

    for seq in range(len(envelopes) + 1):
        replayed = await store.read_events_after("abc", seq)
        assert applied(lists_after(envelopes, seq), replayed) == final, seq


async def test_events_after_a_seq_of_types_this_orbit_doesnt_know_are_left_out(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2)])
    with database(state) as connection:
        connection.execute(
            "UPDATE events SET json = replace(json, '\"notice\"', '\"later\"') WHERE seq = 1"
        )

    assert await store.read_events_after("abc", 0) == [notice(2)]


async def test_events_after_a_seq_that_cant_be_read_raise(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.close()

    with pytest.raises(ReadFailed, match=r"Couldn't read the events of the session abc from "):
        await store.read_events_after("abc", 0)


async def test_bounds_are_the_sessions_oldest_seq_the_highest_of_its_workspaces_others_and_its_own(
    open_store: Opener, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    store, other = await open_store(workspace), await open_store(other_workspace)
    assert await store.read_log_bounds("abc", 9) == LogBounds(
        first_seq=None, others_seq=0, own_seq=None
    )
    await store.append("abc", [notice(seq) for seq in (3, 4, 7)])
    await store.append("def", [notice(5, "def")])
    await other.append("ghi", [notice(6, "ghi"), notice(9, "ghi")])

    assert await store.read_log_bounds("abc", 6) == LogBounds(first_seq=3, others_seq=5, own_seq=4)
    assert await store.read_log_bounds("abc", 2) == LogBounds(
        first_seq=3, others_seq=5, own_seq=None
    )
    assert await store.read_log_bounds("def", 9) == LogBounds(first_seq=5, others_seq=7, own_seq=5)


async def test_bounds_that_cant_be_read_raise(open_store: Opener, workspace: Path) -> None:
    store = await open_store(workspace)
    await store.close()

    with pytest.raises(ReadFailed, match=r"Couldn't read where the session abc's log stands in "):
        await store.read_log_bounds("abc", 0)


async def test_a_role_that_cant_be_read_raises_naming_it_the_session_and_the_database(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.close()

    match = r"Couldn't read the planner of the session abc from .*orbit\.db: the store is closed"
    with pytest.raises(ReadFailed, match=match):
        await store.read_role("abc", "planner")


@pytest.mark.parametrize("read", ["after", "bounds"])
async def test_reading_after_a_seq_under_an_id_that_isnt_a_plain_file_name_is_refused(
    open_store: Opener, workspace: Path, read: str
) -> None:
    store = await open_store(workspace)
    with pytest.raises(ValueError, match="Not a session id"):
        await (
            store.read_events_after("../abc", 0)
            if read == "after"
            else store.read_log_bounds("../abc", 0)
        )


MB = 1024 * 1024


def old_database(
    monkeypatch: pytest.MonkeyPatch, state: Path, workspace: Path, version: int
) -> None:
    monkeypatch.setattr(sqlite_schema, "MIGRATIONS", sqlite_schema.MIGRATIONS[:version])
    connection = sqlite_schema.open_database(state / "orbit.db")
    register(connection, workspace.resolve(), None)
    connection.close()


def insert_events(connection: sqlite3.Connection, rows: list[tuple[str, int, int]]) -> None:
    for session, seq, size in rows:
        connection.execute(
            """INSERT INTO events (workspace_id, session_id, seq, type, json, size)
            VALUES ((SELECT id FROM workspaces), ?, ?, 'notice', '{}', ?)""",
            (session, seq, size),
        )


def marks(state: Path) -> tuple[int, list[int]]:
    with database(state) as connection:
        (mark,) = connection.execute("SELECT seq FROM high_water").fetchone()
        forgotten = connection.execute("SELECT forgotten_seq FROM workspaces ORDER BY path")
        return int(mark), [int(seq) for (seq,) in forgotten]


def stored_sizes(state: Path) -> dict[str, tuple[int, int]]:
    with database(state) as connection:
        rows = connection.execute("SELECT session_id, size, trimmed_seq FROM logs")
        return {session: (size, trimmed) for session, size, trimmed in rows}


def sizes_of_events(state: Path) -> dict[str, int]:
    with database(state) as connection:
        rows = connection.execute("SELECT session_id, sum(size) FROM events GROUP BY session_id")
        return {session: size for session, size in rows}


async def test_appends_keep_each_sessions_log_size(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2)])
    await store.append("abc", [notice(3)])
    await store.append("def", [notice(4, "def")])

    assert stored_sizes(state) == {
        session: (size, 0) for session, size in sizes_of_events(state).items()
    }


async def test_events_already_stored_are_skipped_and_counted_once(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2)])
    await store.append("abc", [notice(2, message="again"), notice(3)])

    assert [(seq, decode_event(text)) for _, seq, _, text, _ in logged(state)] == [
        (1, notice(1)),
        (2, notice(2)),
        (3, notice(3)),
    ]
    assert stored_sizes(state) == {"abc": (sizes_of_events(state)["abc"], 0)}


async def test_appending_returns_how_many_events_it_stored_skipping_those_stored_already(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    assert await store.append("abc", [notice(1), notice(2)]) == 2
    assert await store.append("abc", [notice(2), notice(3), notice(4)]) == 2
    assert await store.append("abc", [notice(1), notice(4)]) == 0


async def test_a_log_over_the_limit_keeps_its_newest_events_under_the_target(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(seq) for seq in range(1, 211)])
    await store.trim("abc", MB, MB * 9 // 10)

    kept = [seq for _, seq, *_ in logged(state)]
    size, trimmed = stored_sizes(state)["abc"]
    assert size == sizes_of_events(state)["abc"]
    assert size < MB * 9 // 10
    assert size + len(encode(big(trimmed)).encode()) >= MB * 9 // 10
    assert kept == list(range(trimmed + 1, 211))


async def test_trimming_a_log_leaves_other_sessions_as_they_are(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(seq) for seq in range(1, 211)])
    await store.append("def", [big(211, "def")])
    others = logged(state)[-1:]
    await store.trim("abc", MB, MB * 9 // 10)

    assert logged(state)[-1:] == others
    assert await store.is_trimmed("abc")
    assert not await store.is_trimmed("def")


async def test_a_log_within_the_limit_or_never_written_isnt_trimmed(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(seq) for seq in range(1, 11)])
    before = logged(state)
    await store.trim("abc", sizes_of_events(state)["abc"], 1)
    await store.trim("def", 1, 1)

    assert logged(state) == before and "def" not in stored_sizes(state)
    assert not await store.is_trimmed("abc")


async def test_the_oldest_page_after_trimming_has_nothing_more(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(seq) for seq in range(1, 211)])
    await store.trim("abc", MB, MB * 9 // 10)
    first = (strip_sizes(await store.read_recent_events("abc", by_count(1000))))[0].seq

    assert strip_page_sizes(
        await store.read_events_before("abc", first + 1, by_count(500))
    ) == LogPage((big(first),))
    assert await store.read_log_bounds("abc", first) == LogBounds(
        first_seq=first, others_seq=0, own_seq=first
    )
    assert await store.read_log_bounds("abc", first - 1) == LogBounds(
        first_seq=first, others_seq=0, own_seq=first - 1
    )


async def test_a_log_whose_newest_event_alone_reaches_the_target_keeps_that_event(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(1), big(2)])
    await store.trim("abc", 1, 1)

    assert strip_sizes(await store.read_recent_events("abc", by_count(10))) == [big(2)]
    assert await store.is_trimmed("abc")
    assert stored_sizes(state)["abc"] == (len(encode(big(2)).encode()), 1)
    assert strip_page_sizes(await store.read_events_before("abc", 2, by_count(10))) == LogPage(())
    assert await store.read_log_bounds("abc", 2) == LogBounds(first_seq=2, others_seq=0, own_seq=2)
    assert await store.read_log_bounds("abc", 1) == LogBounds(first_seq=2, others_seq=0, own_seq=1)


async def test_a_log_of_one_event_over_the_limit_is_kept_untrimmed(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(1)])
    await store.trim("abc", 1, 1)

    assert strip_sizes(await store.read_recent_events("abc", by_count(10))) == [big(1)]
    assert not await store.is_trimmed("abc")
    assert stored_sizes(state)["abc"] == (len(encode(big(1)).encode()), 0)


async def test_deleting_a_session_forgets_its_trimmed_log(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(1), big(2)])
    await store.trim("abc", 1, 1)
    await store.delete("abc")

    assert stored_sizes(state) == {} and not await store.is_trimmed("abc")


def workspace_sizes(state: Path) -> dict[str, int]:
    with database(state) as connection:
        rows = connection.execute(
            "SELECT workspace_id, sum(size) FROM events GROUP BY workspace_id"
        )
        return {workspace: size for workspace, size in rows}


async def test_the_log_size_is_read_at_open_as_the_workspaces_sessions_sizes_alone(
    open_store: Opener, state: Path, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    first = await open_store(workspace)
    await first.append("abc", [notice(1), notice(2)])
    await first.append("def", [notice(3, "def")])
    await (await open_store(other_workspace)).append("abc", [big(4)])

    store = await open_store(workspace)

    assert store.log_size() == workspace_sizes(state)[store.workspace_id]
    assert store.log_size() == sum(sizes_of_events(state).values()) - len(encode(big(4)).encode())


async def test_a_workspace_with_nothing_logged_has_a_log_size_of_0(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    assert store.log_size() == 0


async def test_the_log_size_counts_what_appends_add_and_trims_delete(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(seq) for seq in range(1, 211)])
    await store.append("def", [notice(211, "def")])
    appended = (store.log_size(), workspace_sizes(state)[store.workspace_id])
    await store.trim("abc", MB, MB * 9 // 10)

    assert appended[0] == appended[1] > 2 * MB
    assert store.log_size() == workspace_sizes(state)[store.workspace_id] < MB


async def test_the_log_size_drops_the_sessions_forgotten_or_deleted(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2)])
    await store.append("def", [notice(3, "def")])
    await store.append("ghi", [notice(4, "ghi")])

    await store.forget("abc")
    after_forget = store.log_size()
    await store.delete("def")

    assert after_forget == sizes_of_events(state)["ghi"] + len(encode(notice(3, "def")).encode())
    assert store.log_size() == sizes_of_events(state)["ghi"]


def failing_size(connection: sqlite3.Connection, workspace: str) -> int:
    raise sqlite3.OperationalError("disk I/O error")


async def test_an_append_whose_log_size_cant_be_read_again_is_kept_and_the_size_last_read_too(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    open_store: Opener,
    state: Path,
    workspace: Path,
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1)])
    before = store.log_size()
    monkeypatch.setattr(sqlite_log, "log_size", failing_size)
    with caplog.at_level(logging.WARNING):
        assert await store.append("abc", [notice(2), notice(3)]) == 2

    assert [seq for _, seq, *_ in logged(state)] == [1, 2, 3]
    assert store.log_size() == before
    assert f"logs from {state / 'orbit.db'}: disk I/O error" in caplog.text


@pytest.mark.parametrize("call", ["forget", "delete"])
async def test_a_forget_or_delete_whose_log_size_cant_be_read_again_still_drops_the_log(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    open_store: Opener,
    workspace: Path,
    call: str,
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(1), notice(2)])
    before = store.log_size()
    monkeypatch.setattr(sqlite_log, "log_size", failing_size)
    with caplog.at_level(logging.WARNING):
        await (store.forget("abc") if call == "forget" else store.delete("abc"))

    assert strip_sizes(await store.read_recent_events("abc", by_count(10))) == []
    assert store.log_size() == before
    assert "disk I/O error" in caplog.text


async def test_the_log_size_once_read_again_counts_the_writes_it_missed(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    monkeypatch.setattr(sqlite_log, "log_size", failing_size)
    await store.append("abc", [big(1), big(2)])
    await store.trim("abc", 1, 1)
    missed = store.log_size()
    monkeypatch.undo()
    await store.append("abc", [notice(3)])

    assert missed == 0
    assert store.log_size() == workspace_sizes(state)[store.workspace_id] > 0


async def test_upgrading_counts_the_size_of_the_events_logged_before(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    old_database(monkeypatch, state, workspace, 2)
    with database(state) as connection:
        insert_events(connection, [("abc", 1, 10), ("abc", 2, 20), ("def", 3, 5)])
    monkeypatch.undo()
    await open_store(workspace)

    assert stored_sizes(state) == {"abc": (30, 0), "def": (5, 0)}
    assert marks(state) == (3, [0])


async def test_upgrading_from_version_3_starts_the_mark_at_the_highest_seq_and_nothing_forgotten(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    old_database(monkeypatch, state, workspace, 3)
    with database(state) as connection:
        insert_events(connection, [("abc", 4, 10), ("abc", 9, 10)])
    monkeypatch.undo()
    store = await open_store(workspace)

    assert marks(state) == (9, [0])
    assert store.max_seq() == 9


async def test_upgrading_an_empty_log_starts_the_mark_at_0(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    old_database(monkeypatch, state, workspace, 3)
    monkeypatch.undo()
    await open_store(workspace)

    assert marks(state) == (0, [0])


async def test_a_trim_that_fails_is_refused_and_so_is_reading_whether_it_was_trimmed(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(1), big(2)])
    await store.trim("abc", 1, 1)
    await store.close()

    with pytest.raises(StorageFailed, match=r"Couldn't trim the events of the session abc in "):
        await store.trim("abc", 1, 1)
    match = r"Couldn't read whether the session abc's log was trimmed in .*orbit\.db: "
    with pytest.raises(ReadFailed, match=match):
        await store.is_trimmed("abc")


@pytest.mark.parametrize("call", ["trim", "trimmed"])
async def test_trimming_under_an_id_that_isnt_a_plain_file_name_is_refused(
    open_store: Opener, workspace: Path, call: str
) -> None:
    store = await open_store(workspace)
    with pytest.raises(ValueError, match="Not a session id"):
        await (store.trim("../abc", 1, 1) if call == "trim" else store.is_trimmed("../abc"))


async def test_forgetting_a_session_deletes_its_events_and_log_alone(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    await store.append("abc", [big(1), big(2)])
    await store.append("def", [notice(3, "def")])
    await store.trim("abc", 1, 1)
    await store.forget("abc")

    assert [session for session, *_ in logged(state)] == ["def"]
    assert list(stored_sizes(state)) == ["def"] and not await store.is_trimmed("abc")
    assert [s.id for s in await store.list_sessions()] == ["abc"]


async def test_a_forget_that_fails_is_refused(open_store: Opener, workspace: Path) -> None:
    store = await open_store(workspace)
    await store.close()

    with pytest.raises(StorageFailed, match=r"Couldn't delete the events of the session abc from "):
        await store.forget("abc")


async def test_forgetting_under_an_id_that_isnt_a_plain_file_name_is_refused(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    with pytest.raises(ValueError, match="Not a session id"):
        await store.forget("../abc")


Drop = Callable[[OwnView, str], Awaitable[None]]
DROPS: list[Drop] = [OwnView.forget, OwnView.delete]


@pytest.mark.parametrize("drop", DROPS, ids=["forget", "delete"])
async def test_seq_resumes_past_events_forgotten_or_deleted(
    open_store: Opener, workspace: Path, drop: Drop
) -> None:
    store = await open_store(workspace)
    await store.append("auth", [notice(seq, "auth") for seq in range(1, 6)])
    await store.append("x", [notice(seq, "x") for seq in range(6, 21)])
    await drop(store, "x")
    await store.close()
    reopened = await open_store(workspace)

    assert reopened.max_seq() == 20
    assert await reopened.latest_seq() == 20


async def test_the_mark_is_the_highest_seq_appended_in_any_workspace(
    open_store: Opener, state: Path, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    store, other = await open_store(workspace), await open_store(other_workspace)
    await other.append("abc", [notice(8)])
    await store.append("abc", [notice(3)])
    await store.append("abc", [])

    assert marks(state)[0] == 8


async def test_the_mark_never_counts_down_from_the_highest_seq_stored(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(4)])
    with database(state) as connection:
        connection.execute("UPDATE high_water SET seq = 0")
    await store.close()

    assert (await open_store(workspace)).max_seq() == 4


async def test_a_reserved_seq_raises_the_mark_counted_from_then_on_and_once_reopened(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [notice(5)])
    await store.reserve(100)
    await store.reserve(50)
    assert store.max_seq() == 100
    await store.close()

    assert marks(state)[0] == 100
    assert (await open_store(workspace)).max_seq() == 100


async def test_a_reservation_that_fails_is_a_storage_failure_naming_the_database(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.close()

    with pytest.raises(StorageFailed, match=r"Couldn't reserve the seq numbers up to 100 in "):
        await store.reserve(100)


@pytest.mark.parametrize("drop", DROPS, ids=["forget", "delete"])
async def test_a_frontend_that_last_saw_a_forgotten_sessions_events_isnt_replayed(
    open_store: Opener, workspace: Path, drop: Drop
) -> None:
    store = await open_store(workspace)
    await store.append("auth", [notice(seq, "auth") for seq in range(1, 6)])
    await store.append("x", [notice(seq, "x") for seq in range(6, 21)])
    await drop(store, "x")
    await store.append("auth", [notice(21, "auth"), notice(22, "auth")])

    bounds = await store.read_log_bounds("auth", 20)
    assert bounds == LogBounds(first_seq=1, others_seq=20, own_seq=5)
    assert not can_replay(20, 22, bounds)


async def test_a_frontend_that_saw_the_open_sessions_events_after_those_forgotten_is_replayed(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("auth", [notice(seq, "auth") for seq in range(1, 6)])
    await store.append("x", [notice(seq, "x") for seq in range(6, 11)])
    await store.forget("x")
    await store.append("auth", [notice(seq, "auth") for seq in range(11, 16)])

    bounds = await store.read_log_bounds("auth", 12)
    assert bounds == LogBounds(first_seq=1, others_seq=10, own_seq=12)
    assert can_replay(12, 15, bounds)


async def test_forgetting_keeps_the_highest_seq_forgotten_in_its_workspace_alone(
    open_store: Opener, state: Path, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    store, other = await open_store(workspace), await open_store(other_workspace)
    await store.append("x", [notice(3, "x"), notice(7, "x")])
    await store.append("y", [notice(4, "y")])
    await other.append("z", [notice(9, "z")])
    await store.forget("x")
    await store.forget("y")
    await store.forget("never-logged")
    await other.forget("never-logged")

    forgotten = dict(
        zip(sorted([str(workspace), str(other_workspace)]), marks(state)[1], strict=True)
    )
    assert forgotten == {str(workspace): 7, str(other_workspace): 0}
    assert await other.read_log_bounds("z", 9) == LogBounds(first_seq=9, others_seq=0, own_seq=9)


async def test_trimming_leaves_the_highest_seq_forgotten_and_the_next_seq_alone(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.append("abc", [big(1), big(2), big(3)])
    await store.trim("abc", 1, 1)
    await store.close()
    reopened = await open_store(workspace)

    assert await reopened.is_trimmed("abc")
    assert marks(state) == (3, [0])
    assert reopened.max_seq() == 3
