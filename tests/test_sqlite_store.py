import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import closing
from datetime import timedelta, timezone
from pathlib import Path

import pytest

from orbit.agent.application.ports import (
    LockLeft,
    ReadFailed,
    SessionStore,
    StorageFailed,
    StoredSession,
    StoreFailed,
)
from orbit.agent.domain.merge_holds import FindingHold, Hold
from orbit.agent.domain.reports import NewReport
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount
from orbit.agent.domain.sessions import SavedWaiting, SessionRecord, Unreadable
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.external import sqlite_schema, sqlite_store
from orbit.agent.external.sqlite_schema import StoreError
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.protocol import EventEnvelope, Notice, ReportShown, TaskSpec, TaskState
from tests.agent_fakes import by_count, notice, settled, strip_sizes
from tests.git_repo import git
from tests.os_errors import DENIED
from tests.store_views import (
    WHEN,
    Opener,
    OwnView,
    database,
    fill_up,
    record,
    statement_started,
    store_threads,
)


async def test_the_sqlite_store_is_a_session_store(open_store: Opener, workspace: Path) -> None:
    store: SessionStore = await open_store(workspace)
    assert store is not None


async def test_the_state_directory_and_database_are_the_owners_alone_in_wal_mode(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    await open_store(workspace)
    assert state.stat().st_mode & 0o777 == 0o700
    assert (state / "orbit.db").stat().st_mode & 0o777 == 0o600
    with database(state) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)


async def test_sessions_and_the_review_count_survive_closing(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    await store.save_review_count(SuperReviewCount(2, "abc", 3, {"a.py": 1, "b.py": 3}))
    await store.close()
    reopened = await open_store(workspace)
    assert await reopened.load("abc") == record()
    assert await reopened.load_review_count() == SuperReviewCount(
        2, "abc", 3, {"a.py": 1, "b.py": 3}
    )


async def test_the_knowledge_reviews_count_survives_closing_beside_the_super_reviews(
    open_store: Opener, workspace: Path
) -> None:
    knowledge = KnowledgeCount({"knowledge-review": "def"}, 2, {"docs/a.md": 2})
    store = await open_store(workspace)
    await store.save_review_count(SuperReviewCount(2, "abc", 3, {}, knowledge))
    await store.close()
    reopened = await open_store(workspace)
    assert await reopened.load_review_count() == SuperReviewCount(2, "abc", 3, {}, knowledge)


async def test_a_sessions_work_waiting_to_merge_survives_closing_in_order(
    open_store: Opener, workspace: Path
) -> None:
    states = [
        TaskState(id=task_id, task=TaskSpec(prompt=f"Add {task_id}."), status="completed")
        for task_id in ("2", "1")
    ]
    waiting = (SavedWaiting(state=states[0], count=3), SavedWaiting(state=states[1], count=1))
    saved = record().model_copy(update={"tasks": tuple(states), "waiting": waiting})
    store = await open_store(workspace)
    await store.save(saved)
    await store.close()
    reopened = await open_store(workspace)
    assert await reopened.load("abc") == saved


async def test_merge_holds_survive_closing_beside_the_review_count(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    assert await store.load_merge_holds() == ()
    await store.save_merge_holds((HOLD,))
    assert await store.load_review_count() == SuperReviewCount(0)
    await store.save_review_count(SuperReviewCount(2))
    await store.close()
    reopened = await open_store(workspace)
    assert await reopened.load_merge_holds() == (HOLD,)
    assert await reopened.load_review_count() == SuperReviewCount(2)
    await reopened.save_merge_holds(())
    assert await reopened.load_merge_holds() == ()
    assert await reopened.load_review_count() == SuperReviewCount(2)


async def test_schedules_last_fired_times_survive_closing_beside_the_review_count(
    open_store: Opener, workspace: Path
) -> None:
    fired = {"nightly": WHEN, "weekly": WHEN.astimezone(timezone(timedelta(hours=-4)))}
    store = await open_store(workspace)
    assert await store.load_fired_times() == {}
    await store.save_fired_times(fired)
    await store.save_review_count(SuperReviewCount(2))
    await store.close()
    reopened = await open_store(workspace)
    assert await reopened.load_fired_times() == fired
    assert await reopened.load_review_count() == SuperReviewCount(2)
    await reopened.save_fired_times({"nightly": WHEN})
    assert await reopened.load_fired_times() == {"nightly": WHEN}
    assert await reopened.load_review_count() == SuperReviewCount(2)


def save_the_count_as_that_version_did(state: Path) -> None:
    with database(state) as connection:
        connection.execute(
            """UPDATE reviews SET since_super = 2, last_super_commit = 'abc', super_reviews = 3,
            sampled = '{"a.py": 1}'"""
        )


async def test_the_migration_keeping_last_fired_times_keeps_the_review_count_and_holds(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", sqlite_schema.MIGRATIONS[:15])
        older = await open_store(workspace)
        await older.save_merge_holds((HOLD,))
        await older.close()
    save_the_count_as_that_version_did(state)
    store = await open_store(workspace)
    assert await store.load_review_count() == SuperReviewCount(2, "abc", 3, {"a.py": 1})
    assert await store.load_merge_holds() == (HOLD,)
    assert await store.load_fired_times() == {}


async def test_last_fired_times_that_cant_be_parsed_are_read_as_none(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_fired_times({"nightly": WHEN})
    with database(state) as connection:
        connection.execute("""UPDATE reviews SET fired = '{"nightly": "yesterday"}'""")
    assert await store.load_fired_times() == {}


@pytest.mark.parametrize("ended_at", ["yesterday", "2026-10-17T14:30:00", 1792247400])
async def test_a_landing_whose_end_time_cant_be_parsed_as_aware_is_left_out(
    open_store: Opener, state: Path, workspace: Path, ended_at: object
) -> None:
    store = await open_store(workspace)
    landed = TaskState(id="1", task=TaskSpec(prompt="Add it."), commit="abc1234", ended_at=WHEN)
    await store.save(record("a").model_copy(update={"tasks": (landed,)}))
    with database(state) as connection:
        connection.execute(
            "UPDATE session_tasks SET task = json_set(task, '$.ended_at', ?)", (ended_at,)
        )
    assert await store.list_landings("open", "abc") == []


async def test_a_failed_save_of_last_fired_times_says_what_the_database_reported(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute("DROP TABLE reviews")
    with pytest.raises(StorageFailed) as failed:
        await store.save_fired_times({"nightly": WHEN})
    assert failed.value.error == "no such table: reviews"
    with pytest.raises(ReadFailed):
        await store.load_fired_times()


async def test_finding_holds_survive_closing_beside_set_holds(
    open_store: Opener, workspace: Path
) -> None:
    holds = (HOLD, FindingHold("bugs-reviewer", "c1", "Fix the crash", "9", "batch-2"))
    store = await open_store(workspace)
    await store.save_merge_holds(holds)
    await store.close()
    reopened = await open_store(workspace)
    assert await reopened.load_merge_holds() == holds


async def test_set_holds_saved_before_findings_held_merges_are_read_as_set_holds(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_merge_holds(())
    older = (
        '[{"name": "stress", "commit": "c1", "step": "Stress tests", "output": "2 failed",'
        ' "fixes": 1}]'
    )
    with database(state) as connection:
        connection.execute("UPDATE reviews SET merge_holds = ?", (older,))
    assert await store.load_merge_holds() == (Hold("stress", "c1", "Stress tests", "2 failed", 1),)


async def test_a_failed_merge_holds_save_says_what_the_database_reported(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute("DROP TABLE reviews")
    with pytest.raises(StorageFailed) as failed:
        await store.save_merge_holds((HOLD,))
    assert failed.value.error == "no such table: reviews"
    with pytest.raises(ReadFailed):
        await store.load_merge_holds()


async def test_each_workspace_has_its_own_sessions_and_review_count(
    open_store: Opener, tmp_path: Path, workspace: Path
) -> None:
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    store, other = await open_store(workspace), await open_store(other_workspace)
    await store.save(record("mine"))
    await other.save(record("theirs"))
    await store.save_review_count(SuperReviewCount(3))
    assert [entry.id for entry in await store.list_sessions()] == ["mine"]
    assert [entry.id for entry in await other.list_sessions()] == ["theirs"]
    assert isinstance(await other.load("mine"), Unreadable)
    assert await other.load_review_count() == SuperReviewCount(0)
    assert await store.acquire("same") and await other.acquire("same")


async def test_record_moves_survive_closing_and_a_later_move_replaces_an_earlier(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    assert await store.load_record_moves() == {}
    await store.save_record_moves(
        {"docs/00001-a.md": "docs/00002-a.md", "00003-b.md": "00004-b.md"}
    )
    await store.save_record_moves({"docs/00001-a.md": "docs/00005-a.md"})
    await store.close()
    reopened = await open_store(workspace)
    assert await reopened.load_record_moves() == {
        "docs/00001-a.md": "docs/00005-a.md",
        "00003-b.md": "00004-b.md",
    }


def new_report(title: str, body: str = "It took 3s.") -> NewReport:
    return NewReport(title, body, "experimenter", "abc", WHEN)


async def test_reports_are_numbered_from_1_listed_newest_first_and_survive_closing(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    assert await store.list_reports() == []
    assert await store.save_report(new_report("Timings")) == 1
    assert await store.save_report(new_report("Memory", "Peaked at 2 GB.")) == 2
    await store.close()
    reopened = await open_store(workspace)
    assert [(report.id, report.title) for report in await reopened.list_reports()] == [
        (2, "Memory"),
        (1, "Timings"),
    ]
    assert await reopened.load_report(2) == ReportShown(
        id=2, title="Memory", body="Peaked at 2 GB.", author="experimenter", time=WHEN
    )
    assert (await reopened.list_reports())[0].time == WHEN


async def test_a_report_deleted_is_gone_and_an_unknown_one_is_none(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_report(new_report("Timings"))
    assert await store.delete_report(1)
    assert not await store.delete_report(1)
    assert await store.load_report(1) is None
    assert await store.list_reports() == []


async def test_a_deleted_reports_id_is_never_given_again(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_report(new_report("Timings"))
    await store.save_report(new_report("Memory"))
    assert await store.delete_report(2)
    assert await store.save_report(new_report("Disk")) == 3
    assert await store.load_report(2) is None


async def test_deleting_every_report_doesnt_restart_the_numbering(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_report(new_report("Timings"))
    assert await store.delete_report(1)
    assert await store.save_report(new_report("Memory")) == 2


async def test_a_database_with_reports_from_before_the_counter_numbers_after_the_highest(
    monkeypatch: pytest.MonkeyPatch, open_store: Opener, state: Path, workspace: Path
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(sqlite_schema, "MIGRATIONS", sqlite_schema.MIGRATIONS[:11])
        await (await open_store(workspace)).close()
    with database(state) as connection:
        for report_id in (1, 4):
            connection.execute(
                "INSERT INTO reports VALUES"
                " ((SELECT id FROM workspaces), ?, 't', 'b', 'a', 's', ?)",
                (report_id, WHEN.isoformat()),
            )
    store = await open_store(workspace)
    assert await store.save_report(new_report("Disk")) == 5


async def test_a_workspace_is_registered_once_by_path_and_its_fingerprint_kept_current(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    await (await open_store(workspace)).close()
    git(workspace, "init", "-q", "-b", "main")
    git(workspace, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "--allow-empty",
        "-m", "x")  # fmt: skip
    await open_store(workspace / ".")
    with database(state) as connection:
        rows = connection.execute("SELECT path, fingerprint, name FROM workspaces").fetchall()
    assert rows == [(str(workspace), f"{git(workspace, 'rev-parse', 'HEAD')} ", "project")]


async def test_a_record_that_isnt_json_is_unreadable_but_still_listed(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record("b"))
    with database(state) as connection:
        connection.execute("UPDATE sessions SET record = '{oops'")
    loaded = await store.load("b")
    assert isinstance(loaded, Unreadable)
    assert loaded.reason.startswith("it isn't JSON")
    assert await store.list_sessions() == [StoredSession("b", loaded, locked=False)]


async def test_a_missing_session_isnt_saved(open_store: Opener, workspace: Path) -> None:
    assert await (await open_store(workspace)).load("abc") == Unreadable("it isn't saved")


@pytest.fixture
async def shared(state: Path) -> AsyncIterator[SqliteStore]:
    """One store in ``state``, shared by the views of a test, closed after it."""
    store = await SqliteStore.open(state)
    yield store
    await store.close()


async def test_two_views_of_one_store_see_only_their_own_sessions_and_review_counts(
    shared: SqliteStore,
) -> None:
    mine, theirs = shared.workspace_view("mine"), shared.workspace_view("theirs")
    await register_ids(shared, "mine", "theirs")
    await mine.save(record("a"))
    await theirs.save(record("b"))
    await mine.save_review_count(SuperReviewCount(3))
    assert [entry.id for entry in await mine.list_sessions()] == ["a"]
    assert [entry.id for entry in await theirs.list_sessions()] == ["b"]
    assert isinstance(await theirs.load("a"), Unreadable)
    assert (await mine.load_review_count(), await theirs.load_review_count()) == (
        SuperReviewCount(3),
        SuperReviewCount(),
    )
    await mine.save_record_moves({"docs/00001-a.md": "docs/00002-a.md"})
    assert await theirs.load_record_moves() == {}
    assert await mine.save_report(new_report("Mine")) == 1
    assert await theirs.list_reports() == []
    assert await theirs.save_report(new_report("Theirs")) == 1
    assert await theirs.load_report(1) != await mine.load_report(1)
    assert (mine.workspace_id, theirs.workspace_id) == ("mine", "theirs")


async def test_two_views_of_one_store_see_only_their_own_events_but_share_one_seq(
    shared: SqliteStore,
) -> None:
    mine, theirs = shared.workspace_view("mine"), shared.workspace_view("theirs")
    await register_ids(shared, "mine", "theirs")
    await mine.append("abc", [EventEnvelope(seq=1, session="abc", payload=Notice(message="a"))])
    await theirs.append("abc", [EventEnvelope(seq=2, session="abc", payload=Notice(message="b"))])
    assert [
        envelope.seq for envelope in strip_sizes(await mine.read_recent_events("abc", by_count(10)))
    ] == [1]
    assert [
        envelope.seq
        for envelope in strip_sizes(await theirs.read_recent_events("abc", by_count(10)))
    ] == [2]
    assert (mine.max_seq(), theirs.max_seq(), shared.max_seq()) == (2, 2, 2)
    assert await mine.latest_seq() == 2


async def test_two_views_of_one_workspace_share_its_locks(shared: SqliteStore, state: Path) -> None:
    first, second = shared.workspace_view("w"), shared.workspace_view("w")
    assert await first.acquire("abc")
    assert await second.acquire("abc")
    other = await SqliteStore.open(state)
    try:
        assert not await other.workspace_view("w").acquire("abc")
    finally:
        await other.close()


async def test_a_view_made_after_the_store_closed_takes_no_lock(state: Path) -> None:
    store = await SqliteStore.open(state)
    await store.close()
    with pytest.raises(StoreFailed, match="closed"):
        await store.workspace_view("w").acquire("abc")


async def register_ids(store: SqliteStore, *workspace_ids: str) -> None:
    def insert(connection: sqlite3.Connection) -> None:
        for workspace_id in workspace_ids:
            connection.execute(
                "INSERT INTO workspaces (id, path, name) VALUES (?, ?, ?)",
                (workspace_id, f"/{workspace_id}", workspace_id),
            )

    await store.run("Couldn't register", insert)


async def test_locks_live_in_the_workspaces_directory_under_the_state_directory(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    await (await open_store(workspace)).acquire("abc")
    assert [path.name for path in (state / "locks").glob("*/*")] == ["abc.lock"]


async def test_closing_lets_go_of_the_stores_locks(open_store: Opener, workspace: Path) -> None:
    store, other = await open_store(workspace), await open_store(workspace)
    assert await store.acquire("abc")
    assert not await other.acquire("abc")
    await store.close()
    assert await other.acquire("abc")


async def test_sessions_whose_locks_cant_be_checked_fail_to_list(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    (state / "locks").write_text("in the way")
    with pytest.raises(ReadFailed, match=r"Couldn't list the sessions in .*orbit\.db: their"):
        await store.list_sessions()


async def test_sessions_whose_lock_directory_cant_be_made_fail_with_the_bare_reason(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    locks = state / "locks"
    locks.mkdir(exist_ok=True)
    locks.chmod(0o500)
    try:
        with pytest.raises(ReadFailed) as failed:
            await store.list_sessions()
    finally:
        locks.chmod(0o700)
    assert str(failed.value) == (
        f"Couldn't list the sessions in {state / 'orbit.db'}: their locks can't be checked:"
        f" {DENIED}"
    )


async def test_a_broken_database_fails_each_call_as_the_port_says(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute("DROP TABLE sessions")
        connection.execute("DROP TABLE reviews")
    with pytest.raises(StorageFailed, match=r"Couldn't save the session abc to .*orbit\.db"):
        await store.save(record())
    loaded = await store.load("abc")
    assert isinstance(loaded, Unreadable)
    assert loaded.reason.startswith("it can't be read from ")
    with pytest.raises(ReadFailed, match=r"Couldn't list the sessions in .*orbit\.db"):
        await store.list_sessions()
    with pytest.raises(StorageFailed, match=r"Couldn't delete the session abc from .*orbit\.db"):
        await store.delete("abc")
    with pytest.raises(ReadFailed, match=r"Couldn't read the review count from .*orbit\.db"):
        await store.load_review_count()
    with pytest.raises(StorageFailed, match=r"Couldn't save the review count to .*orbit\.db"):
        await store.save_review_count(SuperReviewCount(1))


@pytest.mark.parametrize(
    "failing",
    [
        ("sessions", lambda store: store.save(record()), "Couldn't save the session abc to"),
        (
            "events",
            lambda store: store.append("abc", [notice(1, "abc")]),
            "Couldn't save the events of the session abc to",
        ),
        (
            "record_moves",
            lambda store: store.save_record_moves({"a.md": "b.md"}),
            "Couldn't save the record moves to",
        ),
    ],
)
async def test_a_failed_write_raises_storage_failed_saying_what_and_where(
    open_store: Opener, state: Path, workspace: Path, failing: tuple[str, StoreCall, str]
) -> None:
    table, call, message = failing
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute(f"DROP TABLE {table}")
    with pytest.raises(StorageFailed) as failed:
        await call(store)
    database_file = state / "orbit.db"
    assert str(failed.value) == f"{message} {database_file}: no such table: {table}"
    assert failed.value.database == str(database_file)
    assert failed.value.error == f"no such table: {table}"


async def test_a_delete_whose_lock_file_cannot_be_removed_deletes_and_says_so(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    await store.acquire("other")
    [locks] = (state / "locks").iterdir()
    (locks / "abc.lock").mkdir()
    with pytest.raises(LockLeft) as raised:
        await store.delete("abc")
    message = str(raised.value)
    assert message.startswith("Deleted the session abc, but couldn't remove its lock file ")
    assert str(locks / "abc.lock") in message
    assert await store.list_sessions() == []


async def test_a_closed_store_fails_each_call_as_the_port_says(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    await store.close()
    with pytest.raises(StorageFailed, match=r"Couldn't save the session abc to .*orbit\.db"):
        await store.save(record())
    assert await store.load("abc") == Unreadable(
        f"it can't be read from {state / 'orbit.db'}: the store is closed"
    )
    with pytest.raises(ReadFailed, match=r"Couldn't list the sessions in .*orbit\.db"):
        await store.list_sessions()
    with pytest.raises(StorageFailed, match=r"Couldn't delete the session abc from .*orbit\.db"):
        await store.delete("abc")
    with pytest.raises(ReadFailed, match=r"Couldn't read the review count from .*orbit\.db"):
        await store.load_review_count()
    with pytest.raises(StorageFailed, match=r"Couldn't save the review count to .*orbit\.db"):
        await store.save_review_count(SuperReviewCount(1))


type StoreCall = Callable[[OwnView], Awaitable[object]]
type Outcome = type[StoreFailed] | Callable[[Path], object]


@pytest.mark.parametrize(
    ("call", "outcome"),
    [
        (lambda store: store.save(record()), StorageFailed),
        (
            lambda store: store.load("abc"),
            lambda database: Unreadable(f"it can't be read from {database}: the store is closed"),
        ),
        (lambda store: store.list_sessions(), ReadFailed),
        (lambda store: store.list_task_states("abc", None), ReadFailed),
        (lambda store: store.list_landings("abc", "123"), ReadFailed),
        (lambda store: store.delete("abc"), StorageFailed),
        (lambda store: store.latest_seq(), ReadFailed),
        (lambda store: store.append("abc", [big_notice()]), StorageFailed),
        (lambda store: store.read_recent_events("abc", by_count(10)), ReadFailed),
        (lambda store: store.read_events_before("abc", 10, by_count(10)), ReadFailed),
        (lambda store: store.read_role("abc", "planner"), ReadFailed),
        (lambda store: store.read_events_after("abc", 0), ReadFailed),
        (lambda store: store.read_log_bounds("abc", 0), ReadFailed),
        (lambda store: store.trim("abc", 10, 5), StorageFailed),
        (lambda store: store.is_trimmed("abc"), ReadFailed),
        (lambda store: store.forget("abc"), StorageFailed),
        (lambda store: store.load_review_count(), ReadFailed),
        (lambda store: store.save_review_count(SuperReviewCount(1)), StorageFailed),
        (lambda store: store.load_record_moves(), ReadFailed),
        (lambda store: store.save_record_moves({"00001-a.md": "00002-a.md"}), StorageFailed),
        (lambda store: store.save_report(new_report("Timings")), StorageFailed),
        (lambda store: store.list_reports(), ReadFailed),
        (lambda store: store.load_report(1), ReadFailed),
        (lambda store: store.delete_report(1), StorageFailed),
    ],
)
async def test_each_call_on_a_closed_store_has_its_own_failure(
    open_store: Opener, state: Path, workspace: Path, call: StoreCall, outcome: Outcome
) -> None:
    store = await open_store(workspace)
    await store.close()
    if not isinstance(outcome, type):
        assert await call(store) == outcome(state / "orbit.db")
        return
    with pytest.raises(outcome) as raised:
        await call(store)
    assert type(raised.value) is outcome
    assert str(raised.value).endswith(f"{state / 'orbit.db'}: the store is closed")
    if isinstance(raised.value, StorageFailed):
        assert (raised.value.database, raised.value.error, raised.value.kind) == (
            str(state / "orbit.db"),
            "the store is closed",
            StorageErrorKind.UNKNOWN,
        )


async def test_a_read_that_falls_back_logs_why(
    open_store: Opener, state: Path, workspace: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = await open_store(workspace)
    await store.close()
    with caplog.at_level(logging.WARNING):
        assert isinstance(await store.load("abc"), Unreadable)
    assert f"Couldn't read from {state / 'orbit.db'}: the store is closed" in caplog.text


async def test_acquiring_after_closing_raises_and_takes_no_lock(
    open_store: Opener, workspace: Path
) -> None:
    store, other = await open_store(workspace), await open_store(workspace)
    await store.close()
    with pytest.raises(StoreFailed, match="closed"):
        await store.acquire("abc")
    assert await other.acquire("abc")


def hold_saves_mid_flight(connection: sqlite3.Connection) -> None:
    """Take the database's write lock on ``connection``, so a save waits mid-flight until it's
    rolled back."""
    connection.execute("BEGIN IMMEDIATE")


async def settle_all_but_the_held_save() -> None:
    await settled()


async def test_closing_while_a_call_is_in_flight_finishes_it_and_leaves_no_thread(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    started = await statement_started(store)
    with database(state) as connection:
        hold_saves_mid_flight(connection)
        saving = asyncio.create_task(store.save(record()))
        assert await asyncio.to_thread(started.wait, 5)
        closing_store = asyncio.create_task(store.close())
        await settle_all_but_the_held_save()
        assert not closing_store.done()
        connection.execute("ROLLBACK")
        await closing_store
        await saving
    assert store_threads() == []
    assert await (await open_store(workspace)).load("abc") == record()


async def test_a_cancelled_close_waits_for_the_thread_to_end_before_it_is_cancelled(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    started = await statement_started(store)
    with database(state) as connection:
        hold_saves_mid_flight(connection)
        saving = asyncio.create_task(store.save(record()))
        assert await asyncio.to_thread(started.wait, 5)
        closing_store = asyncio.create_task(store.close())
        await settled()
        closing_store.cancel()
        await settle_all_but_the_held_save()
        assert not closing_store.done()
        connection.execute("ROLLBACK")
        with pytest.raises(asyncio.CancelledError):
            await closing_store
        assert store_threads() == []
        await saving


async def test_a_cancelled_call_leaves_the_store_usable(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    started = await statement_started(store)
    with database(state) as connection:
        connection.execute("BEGIN IMMEDIATE")
        saving = asyncio.create_task(store.save(record("first")))
        assert await asyncio.to_thread(started.wait, 5)
        saving.cancel()
        with pytest.raises(asyncio.CancelledError):
            await saving
        connection.execute("ROLLBACK")
    await store.save(record("second"))
    assert [entry.id for entry in await store.list_sessions()] == ["first", "second"]


async def backed_up(state: Path, target: Path) -> None:
    store = await SqliteStore.open_for_backup(state)
    try:
        await store.backup(target)
    finally:
        await store.close()


async def test_a_backup_holds_the_sessions_and_is_the_owners_alone(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record("first"))
    await store.save(record("second"))
    await backed_up(state, tmp_path / "copy.db")
    assert (tmp_path / "copy.db").stat().st_mode & 0o777 == 0o600
    with closing(sqlite3.connect(tmp_path / "copy.db")) as connection:
        rows = connection.execute("SELECT id FROM sessions ORDER BY id").fetchall()
    assert rows == [("first",), ("second",)]


async def test_a_backup_includes_what_another_open_store_has_written(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    store = await open_store(workspace)
    await store.save(record())
    await backed_up(state, tmp_path / "copy.db")
    await store.save(record("later"))
    with closing(sqlite3.connect(tmp_path / "copy.db")) as connection:
        assert connection.execute("SELECT id FROM sessions").fetchall() == [("abc",)]


async def test_a_backup_replaces_an_existing_file_and_makes_it_the_owners_alone(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    await (await open_store(workspace)).save(record())
    target = tmp_path / "copy.db"
    target.write_text("old")
    target.chmod(0o644)
    await backed_up(state, target)
    assert target.stat().st_mode & 0o777 == 0o600
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("SELECT id FROM sessions").fetchall() == [("abc",)]


async def test_a_backup_from_a_closed_store_is_refused_naming_both_files(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    await (await open_store(workspace)).save(record())
    store = await SqliteStore.open_for_backup(state)
    await store.close()
    match = r"Couldn't back up the database .*orbit\.db to .*copy\.db: the store is closed"
    with pytest.raises(StoreError, match=match):
        await store.backup(tmp_path / "copy.db")
    assert not (tmp_path / "copy.db").exists()


async def test_opening_for_a_backup_registers_no_workspace(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    await open_store(workspace)
    with database(state) as connection:
        connection.execute("DELETE FROM workspaces")
    await backed_up(state, tmp_path / "copy.db")
    with database(state) as connection:
        assert connection.execute("SELECT count(*) FROM workspaces").fetchone() == (0,)


async def test_opening_a_missing_database_for_a_backup_is_refused_creating_nothing(
    state: Path,
) -> None:
    with pytest.raises(StoreError, match=r"no database .*orbit\.db, so nothing to back up"):
        await SqliteStore.open_for_backup(state)
    assert not state.exists()
    assert store_threads() == []


async def test_a_database_that_cant_be_opened_for_a_backup_is_refused(state: Path) -> None:
    (state / "orbit.db").mkdir(parents=True)
    with pytest.raises(StoreError, match=r"Couldn't open the database .*orbit\.db: "):
        await SqliteStore.open_for_backup(state)


async def test_a_backup_that_cant_be_written_is_refused_naming_the_target(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    await open_store(workspace)
    target = tmp_path / "missing" / "copy.db"
    with pytest.raises(StoreError, match=r"Couldn't back up the database .* to .*copy\.db: "):
        await backed_up(state, target)


def stored_ids(state: Path) -> list[str]:
    with database(state) as connection:
        rows = connection.execute("SELECT id FROM sessions ORDER BY id").fetchall()
    return [str(session_id) for (session_id,) in rows]


@pytest.mark.parametrize("name", ["orbit.db", "orbit.db-wal", "orbit.db-shm"])
async def test_a_backup_onto_the_database_or_its_files_is_refused(
    open_store: Opener, state: Path, workspace: Path, name: str
) -> None:
    await (await open_store(workspace)).save(record())
    with pytest.raises(
        StoreError, match=r"Won't back up the database .*orbit\.db onto itself: .*orbit\.db"
    ):
        await backed_up(state, state / name)
    assert stored_ids(state) == ["abc"]


async def test_a_backup_onto_a_link_to_the_database_is_refused(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    await (await open_store(workspace)).save(record())
    link = tmp_path / "link.db"
    link.symlink_to(state / "orbit.db")
    with pytest.raises(StoreError, match="Won't back up the database"):
        await backed_up(state, link)
    assert stored_ids(state) == ["abc"]


async def test_a_backup_onto_a_hard_link_to_the_database_is_refused(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    await (await open_store(workspace)).save(record())
    link = tmp_path / "link.db"
    link.hardlink_to(state / "orbit.db")
    with pytest.raises(StoreError, match="Won't back up the database"):
        await backed_up(state, link)
    assert stored_ids(state) == ["abc"]


class FailingBackup(sqlite3.Connection):
    def backup(self, target: sqlite3.Connection, **kwargs: object) -> None:
        super().backup(target)
        raise sqlite3.OperationalError("disk I/O error")


def failing_backups(monkeypatch: pytest.MonkeyPatch) -> None:
    def open_existing(database: Path) -> sqlite3.Connection:
        return sqlite3.connect(database, factory=FailingBackup, check_same_thread=False)

    monkeypatch.setattr(sqlite_store, "open_existing", open_existing)


async def test_a_failed_backup_keeps_the_file_it_would_have_replaced(
    monkeypatch: pytest.MonkeyPatch,
    open_store: Opener,
    state: Path,
    workspace: Path,
    tmp_path: Path,
) -> None:
    await (await open_store(workspace)).save(record())
    target = tmp_path / "copies" / "copy.db"
    target.parent.mkdir()
    target.write_text("old")
    failing_backups(monkeypatch)
    with pytest.raises(StoreError, match=r"Couldn't back up the database .* to .*copy\.db: disk"):
        await backed_up(state, target)
    assert target.read_text() == "old"
    assert list(target.parent.iterdir()) == [target]


async def test_a_failed_backup_leaves_no_file_behind(
    monkeypatch: pytest.MonkeyPatch,
    open_store: Opener,
    state: Path,
    workspace: Path,
    tmp_path: Path,
) -> None:
    await (await open_store(workspace)).save(record())
    copies = tmp_path / "copies"
    copies.mkdir()
    failing_backups(monkeypatch)
    with pytest.raises(StoreError, match="Couldn't back up the database"):
        await backed_up(state, copies / "copy.db")
    assert list(copies.iterdir()) == []


async def test_a_full_database_fails_its_writes_as_disk_full(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await fill_up(store)
    big = SessionRecord(id="abc", name="x" * 100_000, created=WHEN, last_active=WHEN)
    for write in (store.save(big), store.append("abc", [big_notice()])):
        with pytest.raises(StorageFailed) as failed:
            await write
        assert (failed.value.database, failed.value.error, failed.value.kind) == (
            str(state / "orbit.db"),
            "database or disk is full",
            StorageErrorKind.DISK_FULL,
        )


async def test_a_failed_delete_says_what_the_database_reported(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute("DROP TABLE sessions")
    with pytest.raises(StorageFailed) as failed:
        await store.delete("abc")
    assert (failed.value.database, failed.value.error, failed.value.kind) == (
        str(state / "orbit.db"),
        "no such table: sessions",
        StorageErrorKind.UNKNOWN,
    )


async def test_a_failed_review_count_save_says_what_the_database_reported(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute("DROP TABLE reviews")
    with pytest.raises(StorageFailed) as failed:
        await store.save_review_count(SuperReviewCount(1))
    assert (failed.value.error, failed.value.kind) == (
        "no such table: reviews",
        StorageErrorKind.UNKNOWN,
    )


HOLD = Hold("stress", "1a2b3c4", "Stress tests", "2 failed", 1)


def big_notice() -> EventEnvelope:
    return EventEnvelope(seq=1, session="abc", payload=Notice(message="x" * 100_000))


async def test_the_store_knows_its_workspaces_id(open_store: Opener, workspace: Path) -> None:
    store = await open_store(workspace)
    assert len(store.workspace_id) == 32
