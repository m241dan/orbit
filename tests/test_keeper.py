"""Keeping the open session saved: only once it's used, after each change, locked while open."""

import asyncio
import errno
import os
from collections.abc import Awaitable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from orbit.agent.application.keeper import (
    ALREADY_OPEN,
    AlreadyOpen,
    Contents,
    Left,
    NewSessions,
    Opened,
    SessionKeeper,
    local_now,
)
from orbit.agent.application.ports import StoreFailed
from orbit.agent.application.storage_halt import StorageHalt
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.reviews import LaneSnapshot, PlannerSnapshot
from orbit.agent.domain.sessions import (
    OPEN_UNDELETABLE,
    OPEN_UNRENAMABLE,
    SavedParked,
    SessionRecord,
)
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.task_rows import TaskRow, TaskRows
from orbit.agent.external.session_locks import SessionLocks
from orbit.protocol import (
    BUSY,
    INTERNAL,
    INVALID,
    LOCKED,
    SAVE_FAILED,
    STORAGE_FAILED,
    UNKNOWN,
    ErrorOccurred,
    Notice,
    Settings,
    TaskState,
    Usage,
)
from tests.agent_fakes import HALTED, START, FakeHalt, FakeStore, Ticks
from tests.keeper_fakes import EMPTY, TASK, WITH_TASK, WITHOUT_TASK, Published, save
from tests.session_builders import on_claude
from tests.waiting import eventually

SPENT = Usage(input_tokens=500, cost_usd=1.4, turns=3)
UNLOCKABLE = "Couldn't unlock the session x.lock: read-only"


def keeper_for(store: FakeStore | None) -> tuple[SessionKeeper, Published]:
    published = Published()
    return SessionKeeper(
        store, published, FakeHalt(), NewSessions(Ticks(), lambda: "session-1")
    ), published


def halting_keeper(store: FakeStore) -> tuple[SessionKeeper, FakeHalt]:
    """A keeper over ``store``, and the halt its failing saves are told to."""
    halt = FakeHalt()
    return SessionKeeper(store, Published(), halt, NewSessions(Ticks(), lambda: "session-1")), halt


def test_a_new_session_is_named_for_when_it_was_opened() -> None:
    keeper, _ = keeper_for(FakeStore())
    assert (keeper.id, keeper.created, keeper.name) == ("session-1", START, "Oct 17 14:30")
    assert not keeper.used


def test_a_session_can_be_renamed() -> None:
    keeper, _ = keeper_for(FakeStore())
    keeper.rename(" auth rework ")
    assert keeper.name == "auth rework"


def test_a_blank_or_missing_name_keeps_the_sessions_name() -> None:
    keeper, _ = keeper_for(FakeStore())
    keeper.rename(" ")
    keeper.rename(None)
    assert keeper.name == "Oct 17 14:30"


@pytest.mark.parametrize("name", [None, "", "  "])
async def test_a_new_session_given_a_blank_or_missing_name_is_named_for_when_it_was_made(
    name: str | None,
) -> None:
    keeper, _ = keeper_for(FakeStore())
    await keeper.renew(name, no_commit)
    assert (keeper.id, keeper.name) == ("session-1", "Oct 17 14:31")


async def test_a_new_session_given_a_name_is_named_so_without_its_spaces() -> None:
    keeper, _ = keeper_for(FakeStore())
    await keeper.renew(" auth rework ", no_commit)
    assert keeper.name == "auth rework"


def test_by_default_sessions_get_fresh_ids_and_the_local_time() -> None:
    assert NewSessions().new_id() != NewSessions().new_id()
    assert local_now().utcoffset() is not None


async def test_an_unused_session_is_not_saved_or_locked() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, EMPTY)
    await keeper.close()
    assert store.saved == [] and store.locked == set() and store.released == []


async def test_a_session_with_a_task_is_saved_as_it_is() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    reviews = LaneSnapshot(planner=PlannerSnapshot())
    contents = Contents(
        role_settings={"planner": Settings(model="opus")},
        conversations={"planner": on_claude("c1")},
        tasks=(TASK,),
        reviews=reviews,
        spent=SPENT,
    )
    await save(keeper, contents)
    assert keeper.used
    [record] = store.saved
    assert (record.id, record.name, record.created) == ("session-1", "Oct 17 14:30", START)
    assert record.role_settings == {"planner": Settings(model="opus")}
    assert record.conversations == {"planner": on_claude("c1")}
    assert record.tasks == (TASK,) and record.reviews == reviews and record.spent == SPENT


async def test_a_sessions_paired_work_parked_is_saved_with_it() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    parked = SavedParked(
        task_id="1", pair_id="p1", state=TASK, start="a1", tip="a2", base="b1", ref="refs/x"
    )
    await save(keeper, replace(WITH_TASK, parked=(parked,)))
    [record] = store.saved
    assert record.parked == (parked,)


async def test_a_session_that_spent_more_is_saved_again() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    await save(keeper, replace(WITH_TASK, spent=SPENT))
    assert [r.spent for r in store.saved] == [Usage(), SPENT]


def test_the_open_sessions_summary_shows_what_it_spent() -> None:
    keeper, _ = keeper_for(FakeStore())
    summary = keeper.summary((TASK,), SPENT, None)
    assert (summary.usage, summary.counts, summary.current) == (SPENT, {"pending": 1}, True)


async def test_a_session_marked_used_is_saved_without_tasks() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    keeper.use()
    await save(keeper, EMPTY)
    assert [r.tasks for r in store.saved] == [()]


async def test_a_session_that_had_a_task_stays_used_without_it() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    await save(keeper, WITHOUT_TASK)
    assert [r.tasks for r in store.saved] == [(TASK,), ()]


async def test_an_unchanged_session_is_not_saved_again() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    await save(keeper, WITH_TASK)
    assert len(store.saved) == 1


async def test_each_save_is_last_active_when_it_was_saved() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    await save(keeper, WITHOUT_TASK)
    assert [r.last_active for r in store.saved] == [
        START + timedelta(minutes=1),
        START + timedelta(minutes=2),
    ]
    assert all(r.created == START for r in store.saved)


async def test_saves_at_once_are_written_in_turn_the_newest_last() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    current = [WITH_TASK]
    first = asyncio.ensure_future(keeper.save(lambda: current[0]))
    await asyncio.sleep(0)  # The first save is writing.
    current[0] = WITHOUT_TASK
    await asyncio.gather(first, keeper.save(lambda: current[0]))
    assert [r.tasks for r in store.saved] == [(TASK,), ()]


class HeldStore(FakeStore):
    """A store whose session saves wait, once begun, until ``go_on`` is set."""

    def __init__(self) -> None:
        super().__init__()
        self.begun = asyncio.Event()
        self.go_on = asyncio.Event()

    async def save(self, record: SessionRecord, changed: TaskRows | None = None) -> None:
        self.begun.set()
        await self.go_on.wait()
        await super().save(record, changed)


async def test_a_rename_while_a_save_is_written_is_saved_after_it() -> None:
    store = HeldStore()
    keeper, _ = keeper_for(store)
    writing = asyncio.ensure_future(save(keeper, WITH_TASK))
    await store.begun.wait()
    keeper.rename("auth rework")
    store.go_on.set()
    await writing
    await save(keeper, WITH_TASK)
    assert [r.name for r in store.saved] == ["Oct 17 14:30", "auth rework"]


async def test_a_session_renamed_to_its_own_name_is_not_saved_again() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    keeper.rename(keeper.name)
    await save(keeper, WITH_TASK)
    assert len(store.saved) == 1


async def test_the_session_is_locked_on_its_first_save_and_released_on_close() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    assert store.locked == {"session-1"}
    await save(keeper, EMPTY)
    await keeper.close()
    assert store.locked == set() and store.released == ["session-1"]


async def test_a_closed_session_is_not_saved() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await keeper.close()
    await save(keeper, WITH_TASK)
    assert store.saved == [] and store.released == []


async def test_an_open_once_closed_is_refused_and_takes_no_lock() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    acquired: list[str] = []

    async def acquiring() -> None:
        acquired.append("lock")

    store.on_acquire = acquiring
    keeper, _ = keeper_for(store)
    await keeper.close()
    loaded: list[SessionRecord] = []

    with pytest.raises(Refused, match="Orbit is stopping") as refused:
        await keeper.open("other", loaded.append)
    assert refused.value.code == INVALID
    assert acquired == [] and loaded == [] and keeper.id == "session-1"


async def test_a_renewal_once_closed_is_refused_and_commits_nothing() -> None:
    keeper, _ = keeper_for(FakeStore())
    await keeper.close()
    commits: list[str] = []

    with pytest.raises(Refused, match="Orbit is stopping") as refused:
        await keeper.renew(None, lambda: commits.append("commit"))
    assert refused.value.code == INVALID
    assert commits == [] and keeper.id == "session-1"


async def test_a_lock_held_elsewhere_is_reported_and_nothing_is_saved() -> None:
    store = FakeStore()
    store.free = False
    keeper, published = keeper_for(store)
    await save(keeper, WITH_TASK)
    await save(keeper, EMPTY)
    await keeper.close()
    assert published.errors == [
        "Another orbit has the session session-1 open, so it won't be saved."
    ]
    assert store.saved == [] and store.released == []


async def test_a_lock_held_elsewhere_is_never_tried_again() -> None:
    store = FakeStore()
    store.free = False
    keeper, published = keeper_for(store)
    await save(keeper, WITH_TASK)
    store.free = True

    assert await keeper.retry(lambda: EMPTY) is None
    assert published.codes == [LOCKED]
    assert store.saved == [] and store.locked == set() and not keeper.kept


async def test_a_lock_that_cannot_be_taken_halts_the_session_unkept() -> None:
    store = FakeStore()
    store.lock_failure = "Couldn't lock the session x.lock: disk full"
    keeper, halt = halting_keeper(store)
    await save(keeper, WITH_TASK)
    assert halt.failures == [
        (FailedWrite.SESSION_RECORD, "Couldn't lock the session x.lock: disk full")
    ]
    assert store.saved == [] and not keeper.kept


class LockingStore(FakeStore):
    """A store taking its sessions' locks as files in ``directory``."""

    def __init__(self, directory: Path) -> None:
        super().__init__()
        self.locks = SessionLocks(directory)

    async def acquire(self, session_id: str) -> bool:
        return await self.locks.acquire(session_id)


@pytest.mark.parametrize(
    ("number", "cause"),
    [
        (errno.ENOSPC, "The disk is full: free space on the disk holding {lock}."),
        (errno.EROFS, "{lock} can't be written: check the owner and mode of the state directory"),
    ],
)
async def test_a_lock_file_that_cannot_be_written_halts_the_session_naming_the_cause(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, number: int, cause: str
) -> None:
    def fail(fd: int, length: int) -> None:
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(os, "ftruncate", fail)
    published = Published()
    halt = StorageHalt(published)
    keeper = SessionKeeper(
        LockingStore(tmp_path), published, halt, NewSessions(Ticks(), lambda: "session-1")
    )
    await save(keeper, WITH_TASK)
    await eventually(lambda: published.events, poll=0)
    await halt.close()

    [code], [explanation] = published.codes, published.errors
    lock = tmp_path / "session-1.lock"
    assert code == STORAGE_FAILED and f"saving the session record to {lock} failed" in explanation
    assert cause.format(lock=lock) in explanation


async def test_a_retry_takes_the_lock_that_could_not_be_taken_and_saves_the_session() -> None:
    store = FakeStore()
    store.lock_failure = "disk full"
    keeper, halt = halting_keeper(store)
    await save(keeper, WITH_TASK)
    error = await keeper.retry(lambda: WITH_TASK)
    assert isinstance(error, StoreFailed) and str(error) == "disk full"
    store.lock_failure = None

    assert await keeper.retry(lambda: WITH_TASK) is None
    assert store.locked == {"session-1"} and store.last.tasks == (TASK,) and keeper.kept
    assert len(halt.failures) == 1


async def test_a_session_locked_on_a_retry_lets_go_of_its_lock_on_close() -> None:
    store = FakeStore()
    store.lock_failure = "disk full"
    keeper, forgotten = forgetting_keeper(store)
    await save(keeper, WITH_TASK)
    store.lock_failure = None
    await keeper.retry(lambda: WITH_TASK)
    await keeper.close()
    assert store.released == ["session-1"] and forgotten == []


async def test_a_session_halted_before_its_lock_was_taken_keeps_its_logged_events() -> None:
    store = FakeStore()
    store.lock_failure = "disk full"
    keeper, forgotten = forgetting_keeper(store)
    await save(keeper, WITH_TASK)
    await keeper.close()
    assert store.released == [] and forgotten == []


async def test_a_failing_save_halts_the_session_and_nothing_more_is_saved() -> None:
    store = FakeStore()
    store.failure = "Couldn't save the session: disk full"
    keeper, halt = halting_keeper(store)
    await save(keeper, WITH_TASK)
    store.failure = None
    await save(keeper, EMPTY)
    assert halt.failures == [(FailedWrite.SESSION_RECORD, "Couldn't save the session: disk full")]
    assert store.saved == []


async def test_retrying_saves_the_session_as_it_is_now_though_halted() -> None:
    store = FakeStore()
    store.failure = "disk full"
    keeper, halt = halting_keeper(store)
    await save(keeper, WITH_TASK)
    store.failure = None

    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.tasks == EMPTY.tasks and len(halt.failures) == 1
    assert await keeper.retry(lambda: EMPTY) is None
    assert len(store.saved) == 1  # Unchanged since, so not saved again.


async def test_a_retry_that_fails_returns_the_error_without_telling_the_halt() -> None:
    store = FakeStore()
    store.failure = "disk full"
    keeper, halt = halting_keeper(store)
    await save(keeper, WITH_TASK)

    error = await keeper.retry(lambda: WITH_TASK)
    assert isinstance(error, StoreFailed) and str(error) == "disk full"
    assert len(halt.failures) == 1


async def test_without_a_store_a_retry_saves_nothing() -> None:
    keeper = SessionKeeper(None, Published(), FakeHalt())

    assert await keeper.retry(lambda: WITH_TASK) is None


async def test_saves_that_work_tell_the_halt_nothing() -> None:
    store = FakeStore()
    keeper, halt = halting_keeper(store)
    await save(keeper, WITH_TASK)
    await save(keeper, WITHOUT_TASK)
    assert halt.failures == [] and len(store.saved) == 2


async def test_without_a_store_nothing_is_saved() -> None:
    keeper, published = keeper_for(None)
    keeper.use()
    await save(keeper, WITH_TASK)
    await keeper.close()
    assert published.events == []


async def test_a_lock_that_cannot_be_released_on_close_is_reported() -> None:
    store = FakeStore()
    store.release_failure = UNLOCKABLE
    keeper, published = keeper_for(store)
    await save(keeper, WITH_TASK)
    await keeper.close()
    assert published.errors == [UNLOCKABLE]
    assert published.codes == [SAVE_FAILED]
    await save(keeper, EMPTY)
    assert len(store.saved) == 1


def unreleasable_store_with(session_id: str) -> FakeStore:
    """A store holding the session ``session_id``, whose locks can't be let go of."""
    store = FakeStore()
    store.saved = [SessionRecord(id=session_id, name=session_id, created=START, last_active=START)]
    store.release_failure = UNLOCKABLE
    return store


async def test_a_lock_that_cannot_be_released_on_leaving_is_reported() -> None:
    keeper, published = keeper_for(unreleasable_store_with("old"))
    await keeper.leave(Left("old"), discard=False)
    assert published.errors == [UNLOCKABLE]
    assert published.codes == [SAVE_FAILED]


def refuses(record: SessionRecord) -> None:
    raise Refused(BUSY, "Busy.")


async def test_a_lock_that_cannot_be_released_after_a_refused_open_is_reported() -> None:
    store = unreleasable_store_with("other")
    keeper, published = keeper_for(store)
    with pytest.raises(Refused):
        await keeper.open("other", refuses)
    assert published.errors == [UNLOCKABLE]
    assert published.codes == [SAVE_FAILED]
    assert keeper.id == "session-1"


async def test_a_failed_rename_halts_the_session_and_lets_go_of_its_lock() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    store.failure = "Couldn't save the session: disk full"
    keeper, halt = halting_keeper(store)
    await keeper.rename_saved("other", "Renamed")
    assert halt.failures == [(FailedWrite.SESSION_RECORD, "Couldn't save the session: disk full")]
    assert store.released == ["other"]


async def test_a_failed_rename_whose_lock_cannot_be_released_halts_and_reports_the_lock() -> None:
    store = unreleasable_store_with("other")
    store.failure = "Couldn't save the session: disk full"
    published = Published()
    halt = FakeHalt()
    keeper = SessionKeeper(store, published, halt, NewSessions(Ticks(), lambda: "session-1"))
    await keeper.rename_saved("other", "Renamed")
    assert halt.failures == [(FailedWrite.SESSION_RECORD, "Couldn't save the session: disk full")]
    assert published.errors == [UNLOCKABLE]


def failed_rename() -> tuple[SessionKeeper, Published, FakeStore]:
    """A keeper, what it publishes and its store, whose rename of the saved session ``other``
    failed to save; the store works again."""
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    store.failure = "disk full"
    keeper, published = keeper_for(store)
    return keeper, published, store


async def test_a_retried_rename_that_works_is_not_saved_again() -> None:
    keeper, _, store = failed_rename()
    await keeper.rename_saved("other", "Renamed")
    store.failure = None

    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.name == "Renamed" and len(store.saved) == 2
    assert await keeper.retry(lambda: EMPTY) is None
    assert len(store.saved) == 2 and store.released == ["other", "other"]


async def test_a_retried_rename_that_fails_again_is_kept_to_retry() -> None:
    keeper, _, store = failed_rename()
    await keeper.rename_saved("other", "Renamed")

    error = await keeper.retry(lambda: EMPTY)
    assert isinstance(error, StoreFailed) and str(error) == "disk full"
    store.failure = None
    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.name == "Renamed" and store.released == ["other"] * 3


async def test_a_pending_rename_of_a_session_since_deleted_is_dropped_and_reported() -> None:
    keeper, published, store = failed_rename()
    await keeper.rename_saved("other", "Renamed")
    store.saved, store.failure = [], None

    assert await keeper.retry(lambda: EMPTY) is None
    assert published.codes == [UNKNOWN]
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.name == "other"


async def test_a_pending_rename_of_a_session_open_elsewhere_is_dropped_and_reported() -> None:
    keeper, published, store = failed_rename()
    await keeper.rename_saved("other", "Renamed")
    store.elsewhere, store.failure = {"other"}, None

    assert await keeper.retry(lambda: EMPTY) is None
    assert published.codes == [LOCKED]
    store.elsewhere = set()
    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.name == "other"


async def retried_through(store: FakeStore, keeper: SessionKeeper) -> None:
    """Check that retrying ``keeper``'s pending rename while ``store`` has a problem fails,
    keeping it, and that it's renamed once ``store`` works, every lock taken let go of."""
    error = await keeper.retry(lambda: EMPTY)
    assert isinstance(error, StoreFailed) and "other" in str(error)
    assert store.last.name == "other" and store.locked == set()
    store.list_failure = store.lock_failure = None
    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.name == "Renamed" and store.locked == set()


async def test_a_pending_rename_retried_while_the_sessions_cannot_be_listed_is_kept() -> None:
    keeper, _, store = failed_rename()
    await keeper.rename_saved("other", "Renamed")
    store.failure, store.list_failure = None, StoreFailed(LISTING_FAILED)
    await retried_through(store, keeper)


async def test_a_pending_rename_retried_while_its_lock_cannot_be_taken_is_kept() -> None:
    keeper, _, store = failed_rename()
    await keeper.rename_saved("other", "Renamed")
    store.failure, store.lock_failure = None, "Couldn't lock the session: read-only"
    await retried_through(store, keeper)


async def test_a_pending_rename_retried_while_its_session_cannot_be_read_is_dropped() -> None:
    keeper, published, store = failed_rename()
    await keeper.rename_saved("other", "Renamed")
    store.failure, store.load_failure = None, "it can't be read from orbit.db: permission denied"

    assert await keeper.retry(lambda: EMPTY) is None
    assert published.codes == [INVALID]
    assert "permission denied" in published.errors[0]
    assert store.released == ["other"] * 2 and store.locked == set()
    store.load_failure = None
    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.name == "other"


async def test_a_rename_that_works_tells_the_halt_nothing() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    keeper, halt = halting_keeper(store)
    await keeper.rename_saved("other", "Renamed")
    assert halt.failures == [] and store.last.name == "Renamed"
    assert store.released == ["other"]


async def test_a_rename_whose_session_cannot_be_read_is_refused_and_lets_go_of_its_lock() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    store.load_failure = "it can't be read from orbit.db: permission denied"
    keeper, published = keeper_for(store)
    with pytest.raises(Refused, match="permission denied"):
        await keeper.rename_saved("other", "Renamed")
    assert published.errors == []
    assert store.released == ["other"] and store.last.name == "other"


async def test_a_failed_delete_whose_lock_cannot_be_released_reports_both() -> None:
    store = unreleasable_store_with("other")
    store.delete_failure = "Couldn't delete the session: read-only"
    keeper, published = keeper_for(store)
    await keeper.delete_saved("other")
    assert published.errors == [UNLOCKABLE, "Couldn't delete the session: read-only"]
    assert published.codes == [SAVE_FAILED, SAVE_FAILED]


async def test_a_session_that_cannot_be_deleted_on_leaving_lets_go_of_its_lock() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="old", name="old", created=START, last_active=START)]
    store.locked = {"old"}
    store.delete_failure = "Couldn't delete the session: read-only"
    keeper, published = keeper_for(store)
    await keeper.leave(Left("old"), discard=True)
    assert published.errors == ["Couldn't delete the session: read-only"]
    assert published.codes == [SAVE_FAILED]
    assert store.released == ["old"] and store.locked == set()


async def test_a_session_that_cannot_be_deleted_or_let_go_of_on_leaving_reports_both() -> None:
    store = unreleasable_store_with("old")
    store.delete_failure = "Couldn't delete the session: read-only"
    keeper, published = keeper_for(store)
    await keeper.leave(Left("old"), discard=True)
    assert published.errors == [UNLOCKABLE, "Couldn't delete the session: read-only"]
    assert published.codes == [SAVE_FAILED, SAVE_FAILED]


async def test_a_session_unreadable_once_locked_is_not_opened_and_lets_go_of_its_lock() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]

    async def break_it() -> None:
        store.broken["other"] = "it isn't JSON"

    store.on_acquire = break_it
    keeper, published = keeper_for(store)
    loaded: list[SessionRecord] = []

    with pytest.raises(Refused, match="it isn't JSON"):
        await keeper.open("other", loaded.append)
    assert published.errors == []
    assert loaded == [] and keeper.id == "session-1"
    assert store.released == ["other"] and store.locked == set()


async def test_an_open_whose_reread_fails_is_refused_and_lets_go_of_its_lock() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    store.load_failure = "it can't be read from orbit.db: permission denied"
    keeper, published = keeper_for(store)
    with pytest.raises(Refused, match="permission denied"):
        await keeper.open("other", lambda record: None)
    assert published.errors == []
    assert keeper.id == "session-1"
    assert store.released == ["other"] and store.locked == set()


async def test_opening_the_session_open_already_takes_no_lock_and_loads_nothing() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="session-1", name="today", created=START, last_active=START)]
    keeper, published = keeper_for(store)
    loaded: list[SessionRecord] = []
    assert await keeper.open("session-1", loaded.append) is ALREADY_OPEN
    assert loaded == [] and published.errors == []
    assert store.locked == set() and store.released == []


LISTING_FAILED = "Couldn't list the sessions in orbit.db: busy"


def unlistable_store_with(session_id: str) -> FakeStore:
    """A store holding the session ``session_id`` whose sessions can't be listed."""
    store = FakeStore()
    store.saved = [SessionRecord(id=session_id, name=session_id, created=START, last_active=START)]
    store.list_failure = StoreFailed(LISTING_FAILED)
    return store


async def test_sessions_that_cannot_be_listed_are_reported_and_none_are_summarised() -> None:
    keeper, published = keeper_for(unlistable_store_with("other"))
    assert await keeper.summaries() == ()
    assert published.errors == [LISTING_FAILED]
    assert published.codes == [INTERNAL]


async def test_an_open_while_the_sessions_cannot_be_listed_is_reported_not_refused() -> None:
    store = unlistable_store_with("other")
    keeper, published = keeper_for(store)
    loaded: list[SessionRecord] = []
    assert await keeper.open("other", loaded.append) is None
    assert published.errors == [LISTING_FAILED]
    assert loaded == [] and keeper.id == "session-1" and store.locked == set()


async def test_a_rename_or_delete_while_the_sessions_cannot_be_listed_does_nothing() -> None:
    store = unlistable_store_with("other")
    keeper, published = keeper_for(store)
    await keeper.rename_saved("other", "Renamed")
    await keeper.delete_saved("other")
    assert published.errors == [LISTING_FAILED]
    assert store.last.name == "other" and store.locked == set()


async def test_listings_failing_in_a_row_are_reported_once() -> None:
    keeper, published = keeper_for(unlistable_store_with("other"))
    assert await keeper.summaries() == ()
    assert await keeper.summaries() == ()
    assert published.errors == [LISTING_FAILED]
    assert published.codes == [INTERNAL]


async def test_a_listing_failing_after_one_that_worked_is_reported_again() -> None:
    store = unlistable_store_with("other")
    keeper, published = keeper_for(store)
    await keeper.summaries()
    store.list_failure = None
    assert [summary.id for summary in await keeper.summaries()] == ["other"]
    store.list_failure = StoreFailed(LISTING_FAILED)
    assert await keeper.summaries() == ()
    assert published.errors == [LISTING_FAILED, LISTING_FAILED]
    assert published.codes == [INTERNAL, INTERNAL]


def forgetting_keeper(store: FakeStore) -> tuple[SessionKeeper, list[str]]:
    """A keeper over ``store``, making ``session-1`` then ``session-2`` and so on, and the
    sessions whose logged events it has removed."""
    forgotten: list[str] = []
    ids = iter(f"session-{n}" for n in range(1, 100))
    new_sessions = NewSessions(Ticks(), lambda: next(ids), forgotten.append)
    return SessionKeeper(store, Published(), FakeHalt(), new_sessions), forgotten


def no_commit() -> None:
    pass


async def test_an_unused_session_closed_has_its_logged_events_removed() -> None:
    keeper, forgotten = forgetting_keeper(FakeStore())
    await keeper.close()
    assert forgotten == ["session-1"]


async def test_a_saved_session_closed_keeps_its_logged_events() -> None:
    keeper, forgotten = forgetting_keeper(FakeStore())
    await save(keeper, WITH_TASK)
    await keeper.close()
    assert forgotten == []


async def test_an_unused_session_left_has_its_logged_events_removed() -> None:
    keeper, forgotten = forgetting_keeper(FakeStore())
    left = await keeper.renew(None, no_commit)
    await keeper.leave(left, discard=False)
    assert left == Left(None) and forgotten == ["session-1"]


async def test_a_saved_session_left_keeps_its_logged_events() -> None:
    keeper, forgotten = forgetting_keeper(FakeStore())
    await save(keeper, WITH_TASK)
    await keeper.leave(await keeper.renew(None, no_commit), discard=False)
    assert forgotten == []


async def test_a_session_discarded_has_its_logged_events_removed_after_its_deletion() -> None:
    store = FakeStore()
    keeper, forgotten = forgetting_keeper(store)
    await save(keeper, WITH_TASK)
    await keeper.leave(await keeper.renew(None, no_commit), discard=True)
    assert store.deleted == ["session-1"] and forgotten == ["session-1"]


async def test_a_saved_session_deleted_has_its_logged_events_removed() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    keeper, forgotten = forgetting_keeper(store)
    await keeper.delete_saved("other")
    assert store.deleted == ["other"] and forgotten == ["other"]


async def test_a_session_that_cannot_be_deleted_keeps_its_logged_events() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    store.delete_failure = "Couldn't delete the session: read-only"
    keeper, forgotten = forgetting_keeper(store)
    await keeper.delete_saved("other")
    assert forgotten == []


async def test_a_session_deleted_whose_lock_file_lingers_counts_as_deleted() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    store.lock_left = "Deleted the session other, but couldn't remove its lock file: read-only"
    published = Published()
    forgotten: list[str] = []
    new_sessions = NewSessions(Ticks(), lambda: "session-1", forgotten.append)
    keeper = SessionKeeper(store, published, FakeHalt(), new_sessions)
    assert await keeper.delete_saved("other") is True
    assert store.deleted == ["other"] and forgotten == ["other"]
    assert published.errors == []
    assert published.events == [Notice(message=store.lock_left)]


async def test_a_session_whose_database_delete_fails_is_not_deleted() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    store.delete_failure = "Couldn't delete the session: read-only"
    keeper, published = keeper_for(store)
    assert await keeper.delete_saved("other") is False
    assert published.codes == [SAVE_FAILED] and store.released == ["other"]


def loads(record: SessionRecord) -> None:
    pass


async def test_opening_a_saved_session_catches_up_on_its_log_once_locked_before_switching() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    caught_up: list[tuple[str, set[str]]] = []

    async def catch_up() -> None:
        caught_up.append((keeper.id, set(store.locked)))

    keeper = SessionKeeper(
        store, Published(), FakeHalt(), NewSessions(Ticks(), lambda: "one", catch_up=catch_up)
    )
    await keeper.open("other", loads)

    assert caught_up == [("one", {"other"})] and keeper.id == "other"


async def test_an_open_cancelled_while_catching_up_lets_go_of_its_lock() -> None:
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    catching_up = asyncio.Event()

    async def catch_up() -> None:
        catching_up.set()
        await asyncio.Event().wait()

    keeper = SessionKeeper(
        store, Published(), FakeHalt(), NewSessions(Ticks(), lambda: "one", catch_up=catch_up)
    )
    opening = asyncio.create_task(keeper.open("other", loads))
    await catching_up.wait()
    opening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert store.released == ["other"] and store.locked == set()
    assert keeper.id == "one" and not keeper.used


def gated(store: FakeStore) -> tuple[asyncio.Event, asyncio.Event]:
    """Events that the next lock taken in ``store`` has been asked for, and that lets it be
    taken; later locks are taken at once."""
    asked, go = asyncio.Event(), asyncio.Event()

    async def wait() -> None:
        store.on_acquire = None
        asked.set()
        await go.wait()

    store.on_acquire = wait
    return asked, go


async def raced[T](store: FakeStore, first: Awaitable[object], then: Awaitable[T]) -> T:
    """What ``then`` comes to, started once ``first`` is taking its lock in ``store`` and
    given time to run before ``first`` takes it and finishes."""
    asked, go = gated(store)
    started = asyncio.ensure_future(first)
    await asyncio.wait_for(asked.wait(), timeout=1)
    racing = asyncio.ensure_future(then)
    for _ in range(10):
        await asyncio.sleep(0)
    go.set()
    await started
    return await racing


def store_with_other() -> FakeStore:
    """A store holding the saved session ``other``."""
    store = FakeStore()
    store.saved = [SessionRecord(id="other", name="other", created=START, last_active=START)]
    return store


async def test_a_rename_racing_an_open_of_its_session_is_refused_and_keeps_its_lock() -> None:
    store = store_with_other()
    keeper, _ = keeper_for(store)
    with pytest.raises(Refused) as refused:
        await raced(store, keeper.open("other", loads), keeper.rename_saved("other", "Renamed"))
    assert (refused.value.code, refused.value.message) == (INVALID, OPEN_UNRENAMABLE)
    assert keeper.id == "other" and keeper.name == "other"
    assert store.locked == {"other"} and store.released == []
    assert [r.name for r in store.saved] == ["other"]


async def test_a_rename_racing_an_open_saves_nothing_over_the_open_sessions_newer_save() -> None:
    store = store_with_other()
    keeper, _ = keeper_for(store)
    with pytest.raises(Refused):
        await raced(store, keeper.open("other", loads), keeper.rename_saved("other", "Renamed"))
    await save(keeper, WITH_TASK)
    assert store.last.tasks == (TASK,) and store.last.name == "other"
    assert store.locked == {"other"}


async def test_an_open_racing_a_rename_of_its_session_opens_it_renamed_and_locked() -> None:
    store = store_with_other()
    keeper, _ = keeper_for(store)
    opened = await raced(
        store, keeper.rename_saved("other", "Renamed"), keeper.open("other", loads)
    )
    assert not isinstance(opened, AlreadyOpen) and opened is not None
    assert opened.record.name == "Renamed" and keeper.name == "Renamed"
    assert store.locked == {"other"} and store.released == ["other"]


async def test_a_delete_racing_an_open_of_its_session_is_refused_and_keeps_it() -> None:
    store = store_with_other()
    keeper, forgotten = forgetting_keeper(store)
    with pytest.raises(Refused) as refused:
        await raced(store, keeper.open("other", loads), keeper.delete_saved("other"))
    assert (refused.value.code, refused.value.message) == (INVALID, OPEN_UNDELETABLE)
    assert keeper.id == "other" and store.locked == {"other"}
    assert store.deleted == [] and [r.id for r in store.saved] == ["other"]
    assert "other" not in forgotten


async def test_a_pending_rename_of_a_session_opened_since_is_dropped_and_reported() -> None:
    store = store_with_other()
    store.failure = "disk full"
    published, halt = Published(), FakeHalt()
    keeper = SessionKeeper(store, published, halt, NewSessions(Ticks(), lambda: "session-1"))
    await keeper.rename_saved("other", "Renamed")
    store.failure = None
    halt.failures.clear()  # Lifted as if resumed, though the rename is still pending.
    await keeper.open("other", loads)

    assert await keeper.retry(lambda: EMPTY) is None
    assert published.events[-1] == ErrorOccurred(code=INVALID, message=OPEN_UNRENAMABLE)
    assert store.last.name == "other" and store.locked == {"other"}
    assert await keeper.retry(lambda: EMPTY) is None
    assert store.last.name == "other"


def halting_unlocked(store: FakeStore) -> tuple[SessionKeeper, FakeHalt, list[str]]:
    """A keeper over ``store``, its halt and the sessions whose logged events it has removed;
    its session ``session-1`` is used but not yet saved."""
    halt, forgotten = FakeHalt(), list[str]()
    ids = iter(f"session-{n}" for n in range(1, 100))
    new_sessions = NewSessions(Ticks(), lambda: next(ids), forgotten.append)
    return SessionKeeper(store, Published(), halt, new_sessions), halt, forgotten


async def refused_once_halted[T](
    store: FakeStore, keeper: SessionKeeper, then: Awaitable[T]
) -> Refused:
    """Why ``then`` is refused, started while the keeper's first save is taking its lock in
    ``store``, which fails, halting the session."""
    store.lock_failure = "Couldn't lock the session: disk full"
    with pytest.raises(Refused) as refused:
        await raced(store, save(keeper, WITH_TASK), then)
    store.lock_failure = None
    return refused.value


def untouched(store: FakeStore, keeper: SessionKeeper, forgotten: list[str]) -> bool:
    """Whether the keeper still holds its session, unforgotten, and ``store`` holds only the
    saved session ``other``, unlocked."""
    return (
        keeper.id == "session-1"
        and forgotten == []
        and [r.name for r in store.saved] == ["other"]
        and store.locked == set()
        and store.deleted == []
    )


def unexpected(*_: object) -> None:
    raise AssertionError("switched while halted")


async def test_an_open_waiting_on_a_save_that_halts_is_refused_and_switches_nothing() -> None:
    store = store_with_other()
    keeper, halt, forgotten = halting_unlocked(store)
    refused = await refused_once_halted(store, keeper, keeper.open("other", unexpected))
    assert (refused.code, refused.message) == (STORAGE_FAILED, HALTED)
    assert untouched(store, keeper, forgotten) and len(halt.failures) == 1


async def test_a_renewal_waiting_on_a_save_that_halts_is_refused_and_switches_nothing() -> None:
    store = store_with_other()
    keeper, _, forgotten = halting_unlocked(store)
    refused = await refused_once_halted(store, keeper, keeper.renew("Next", unexpected))
    assert (refused.code, refused.message) == (STORAGE_FAILED, HALTED)
    assert untouched(store, keeper, forgotten)


async def test_a_rename_waiting_on_a_save_that_halts_is_refused_and_saves_nothing() -> None:
    store = store_with_other()
    keeper, _, forgotten = halting_unlocked(store)
    refused = await refused_once_halted(store, keeper, keeper.rename_saved("other", "Renamed"))
    assert (refused.code, refused.message) == (STORAGE_FAILED, HALTED)
    assert untouched(store, keeper, forgotten) and store.released == []
    assert await keeper.retry(lambda: EMPTY) is None
    assert "Renamed" not in [r.name for r in store.saved]


async def test_a_delete_waiting_on_a_save_that_halts_is_refused_and_deletes_nothing() -> None:
    store = store_with_other()
    keeper, _, forgotten = halting_unlocked(store)
    refused = await refused_once_halted(store, keeper, keeper.delete_saved("other"))
    assert (refused.code, refused.message) == (STORAGE_FAILED, HALTED)
    assert untouched(store, keeper, forgotten)


async def test_a_rename_waiting_on_a_rename_that_halts_is_refused_keeping_the_first_to_retry() -> (
    None
):
    store = store_with_other()
    store.failure = "disk full"
    keeper, halt = halting_keeper(store)
    with pytest.raises(Refused) as refused:
        await raced(
            store, keeper.rename_saved("other", "First"), keeper.rename_saved("other", "Second")
        )
    assert refused.value.code == STORAGE_FAILED and len(halt.failures) == 1
    store.failure = None

    assert await keeper.retry(lambda: EMPTY) is None
    assert [r.name for r in store.saved] == ["other", "First"]


async def test_a_session_halted_as_an_open_catches_up_keeps_the_logged_events_it_left() -> None:
    store = store_with_other()
    halt, forgotten = FakeHalt(), list[str]()

    async def catch_up() -> None:
        halt.fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))

    new_sessions = NewSessions(Ticks(), lambda: "one", forgotten.append, catch_up)
    keeper = SessionKeeper(store, Published(), halt, new_sessions)
    opened = await keeper.open("other", loads)
    assert isinstance(opened, Opened) and opened.left == Left(None)
    assert keeper.id == "other" and forgotten == []


# The rows of the session's tasks each save writes

SECOND = TaskState(id="2", task=TASK.task)


def changing(*states: TaskState) -> Contents:
    """Holding :data:`TASK` and :data:`SECOND`, with ``states``' rows changed since last taken."""
    rows = {state.id: TaskRow(int(state.id) - 1, state) for state in states}
    return replace(EMPTY, tasks=(TASK, SECOND), changed=TaskRows(written=rows))


async def test_the_first_save_of_a_session_writes_every_tasks_row() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, changing(SECOND))
    assert store.changes == [None]


async def test_a_later_save_writes_only_the_rows_changed_since_the_last() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    await save(keeper, changing(SECOND))
    assert store.changes == [None, changing(SECOND).changed]
    assert store.last.tasks == (TASK, SECOND)


async def test_a_failed_save_writes_its_changed_rows_with_the_next() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    store.failure = "disk full"
    await save(keeper, changing(TASK))
    store.failure = None
    assert await keeper.retry(lambda: changing(SECOND)) is None
    assert store.changes == [None, changing(TASK, SECOND).changed]


async def test_rows_written_are_not_written_again() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    await save(keeper, changing(SECOND))
    await save(keeper, changing())
    assert len(store.saved) == 2


async def test_a_new_session_writes_every_tasks_row_on_its_first_save() -> None:
    store = FakeStore()
    keeper, _ = keeper_for(store)
    await save(keeper, WITH_TASK)
    await keeper.renew(None, no_commit)
    await save(keeper, changing(SECOND))
    assert store.changes == [None, None]
