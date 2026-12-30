import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from orbit.agent.application.failures import ReportedOnce, outcome
from orbit.agent.application.ports import (
    LockLeft,
    Publish,
    SessionStore,
    StoredSession,
    StoreFailed,
)
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.application.tasks import IdMaker, make_id
from orbit.agent.domain.appeals import NO_APPEALS_BOOK, AppealBook
from orbit.agent.domain.autopilot import NO_AUTO, AutoState
from orbit.agent.domain.depth_notes import NOTHING_HEARD, DepthNotes
from orbit.agent.domain.finding_list import Landing, SessionTasks
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.refusals import STOPPING, Refused, reason
from orbit.agent.domain.reviews import LaneSnapshot
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.sessions import (
    OPEN_UNDELETABLE,
    OPEN_UNRENAMABLE,
    SavedConsultation,
    SavedConversation,
    SavedParked,
    SavedWaiting,
    SessionRecord,
    Unreadable,
    default_name,
    deletion_refusal,
    locked_message,
    missing_message,
    newest_first,
    openable,
    record_name,
    renamable,
    save_autopilot,
    session_name,
    stored_summary,
    tasks_summary,
    viewable,
)
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.task_rows import NO_ROWS, TaskRows, merge_rows
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    INTERNAL,
    INVALID,
    LOCKED,
    SAVE_FAILED,
    UNKNOWN,
    ErrorOccurred,
    Notice,
    PlannerDepth,
    SessionSummary,
    Settings,
    TaskState,
    Usage,
)

Clock = Callable[[], datetime]
"""The time now, timezone-aware."""

Forget = Callable[[str], None]
"""Delete the logged events of the session whose id it's given."""

CatchUp = Callable[[], Awaitable[None]]
"""Count the events published from now on past the highest ``seq`` logged. Raises
:class:`ReadFailed` when that can't be read."""

Commit = Callable[[], None]
"""Switch what the session holds. Raises :class:`Refused` when that's refused now."""

Load = Callable[[SessionRecord], None]
"""Switch the session to hold what a saved record does. Raises :class:`Refused` when that's
refused now."""


@dataclass(frozen=True)
class _Action[T]:
    verb: str
    check: Callable[[str, SessionRecord | Unreadable, bool], T | Refused]
    reread: bool = True


def _deletable(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Unreadable | Refused:
    return deletion_refusal(session_id, record, locked) or record


_OPEN = _Action("open", openable)
_RENAME = _Action("rename", renamable)
_DELETE = _Action("delete", _deletable, reread=False)
_VIEW = _Action("view", viewable, reread=False)


@dataclass(frozen=True)
class _Renaming:
    session_id: str
    name: str


@dataclass(frozen=True)
class Left:
    """The session a switch left: its ``id`` while its lock is still held, to
    :meth:`SessionKeeper.leave`."""

    id: str | None


@dataclass(frozen=True)
class Opened:
    left: Left
    record: SessionRecord


@dataclass(frozen=True)
class AlreadyOpen:
    pass


ALREADY_OPEN = AlreadyOpen()


@dataclass(frozen=True)
class LiveSession:
    pass


@dataclass(frozen=True)
class SavedSession:
    record: SessionRecord


@dataclass(frozen=True)
class Unlisted:
    pass


@dataclass(frozen=True)
class DeletedSession:
    pass


LIVE_SESSION = LiveSession()
UNLISTED = Unlisted()
DELETED_SESSION = DeletedSession()

FoundSession = LiveSession | SavedSession | Unlisted | DeletedSession
"""What an id names: the open session, a saved one, one deleted during this run, or nothing
known because the sessions couldn't be listed, which is reported."""


def local_now() -> datetime:
    return datetime.now().astimezone()


@dataclass(frozen=True)
class NewSessions:
    clock: Clock = local_now
    new_id: IdMaker = make_id
    forget: Forget = ignore_change
    catch_up: CatchUp = ignore_awaited


_NEW_SESSIONS = NewSessions()


@dataclass(frozen=True)
class Contents:
    """What a saved session holds of the work, its ``waiting`` work in the order it lands and its
    ``parked`` work in the order it parked. Contents compare equal without their ``tasks``, which
    the rows ``changed`` tell apart, so comparing costs no more as the tasks grow."""

    role_settings: Mapping[str, Settings]
    conversations: Mapping[str, SavedConversation]
    tasks: tuple[TaskState, ...] = field(compare=False)
    reviews: LaneSnapshot | None
    spent: Usage
    planner_notes: tuple[str, ...] = ()
    planner_depth_notes: DepthNotes = NOTHING_HEARD
    planner_depth: PlannerDepth | None = None
    autopilot: AutoState = NO_AUTO
    consultations: tuple[SavedConsultation, ...] = ()
    last_consultation: int = 0
    last_tool_call: int = 0
    last_task: int = 0
    spend: RoleSpend = field(default_factory=RoleSpend)
    waiting: tuple[SavedWaiting, ...] = ()
    habitat_wait: HabitatWait | None = None
    parked: tuple[SavedParked, ...] = ()
    appeals: AppealBook = NO_APPEALS_BOOK
    unchecked: tuple[str, ...] = ()
    changed: TaskRows = field(default=NO_ROWS, compare=False)


class SessionKeeper:
    """The open session, saved in ``store`` once it's used, and locked there from its first save
    until :meth:`close` or until another session is opened in its place. A failing save halts the
    session through ``halt``, and nothing is saved while it's halted."""

    def __init__(
        self,
        store: SessionStore,
        publish: Publish,
        halt: Halting,
        new_sessions: NewSessions = _NEW_SESSIONS,
    ) -> None:
        self._store = store
        self._publish = publish
        self._listings = ReportedOnce(publish, INTERNAL)
        self._halt = halt
        self._clock = new_sessions.clock
        self._new_id = new_sessions.new_id
        self._forget = new_sessions.forget
        self._catch_up = new_sessions.catch_up
        self.id = self._new_id()
        self.created = self._clock()
        self.name = default_name(self.created)
        self.used = False
        self._saved: tuple[str, Contents] | None = None
        self._unsaved_rows = NO_ROWS
        self._locked: bool | None = None
        self._closed = False
        self._failed_rename: _Renaming | None = None
        self._deleted: set[str] = set()
        self._saving = asyncio.Lock()

    def rename(self, name: str | None) -> None:
        self.name = session_name(name) or self.name

    @property
    def kept(self) -> bool:
        """Whether the session is saved and its lock held, so it stays saved once left."""
        return bool(self._locked)

    def use(self) -> None:
        self.used = True

    async def save(self, contents: Callable[[], Contents]) -> None:
        """Save the session if it's used and changed. A failing save, or a store failing as the
        lock is taken on its first save, halts the session."""
        store = self._store
        async with self._saving:
            held = self._held(contents)
            await written(self._halt, FailedWrite.SESSION_RECORD, lambda: self._save(store, held))

    async def retry(self, contents: Callable[[], Contents]) -> StoreFailed | None:
        """Save the session though it's halted, then redo a saved session's rename whose save
        failed; returns the store's error, keeping the rename to retry. A rename whose session can't
        be claimed any more is dropped, reported."""
        error = await self._resave(contents)
        if error is not None or self._failed_rename is None:
            return error
        renaming, self._failed_rename = self._failed_rename, None
        try:
            renamed = await self._rename(renaming, resuming=True)
        except Refused as refusal:
            await self._publish(ErrorOccurred(code=refusal.code, message=reason(refusal)))
            return None
        if renamed is False:
            self._failed_rename = renaming
            return StoreFailed(
                f"Couldn't claim the saved session {renaming.session_id} to rename it."
            )
        return renamed if isinstance(renamed, StoreFailed) else None

    async def _resave(self, contents: Callable[[], Contents]) -> StoreFailed | None:
        async with self._saving:
            return await self._save(self._store, self._held(contents))

    def _held(self, contents: Callable[[], Contents]) -> Contents:
        held = contents()
        self.used = self.used or bool(held.tasks)
        self._unsaved_rows = merge_rows(self._unsaved_rows, held.changed)
        return held

    async def _save(self, store: SessionStore, contents: Contents) -> StoreFailed | None:
        if not self._due(contents):
            return None
        locked = await self._lock(store)
        if locked is True:
            return await self._write(store, contents)
        return locked if isinstance(locked, StoreFailed) else None

    def _due(self, contents: Contents) -> bool:
        changed = bool(self._unsaved_rows) or (self.name, contents) != self._saved
        return not self._closed and self.used and changed

    async def _lock(self, store: SessionStore) -> StoreFailed | bool:
        if self._locked is None:
            acquired = await self._acquire(store)
            if isinstance(acquired, StoreFailed):
                return acquired
            self._locked = acquired
        return self._locked

    async def _acquire(self, store: SessionStore) -> StoreFailed | bool:
        acquired = await outcome(store.acquire(self.id))
        if acquired is False:
            message = f"Another orbit has the session {self.id} open, so it won't be saved."
            await self._publish(ErrorOccurred(code=LOCKED, message=message))
        return acquired

    async def _write(self, store: SessionStore, contents: Contents) -> StoreFailed | None:
        record = SessionRecord(
            id=self.id,
            name=self.name,
            created=self.created,
            last_active=self._clock(),
            role_settings=dict(contents.role_settings),
            conversations=dict(contents.conversations),
            consultations=contents.consultations,
            last_consultation=contents.last_consultation,
            last_tool_call=contents.last_tool_call,
            last_task=contents.last_task,
            planner_notes=contents.planner_notes,
            planner_depth_notes=contents.planner_depth_notes,
            planner_depth=contents.planner_depth,
            autopilot=save_autopilot(contents.autopilot),
            tasks=contents.tasks,
            waiting=contents.waiting,
            parked=contents.parked,
            habitat_wait=contents.habitat_wait,
            appeals=contents.appeals.appeals,
            last_appeal=contents.appeals.last,
            unchecked=contents.unchecked,
            reviews=contents.reviews,
            spent=contents.spent,
            role_spent=contents.spend.by_role,
            caused_spent=contents.spend.caused,
        )
        changed = None if self._saved is None else self._unsaved_rows
        error = await outcome(store.save(record, changed))
        if isinstance(error, StoreFailed):
            return error
        self._saved, self._unsaved_rows = (record.name, contents), NO_ROWS
        return None

    async def summaries(self) -> tuple[SessionSummary, ...]:
        """The saved sessions, the most recently active first; none when they can't be listed, the
        first such failure since a listing worked reported."""
        stored = await self._stored()
        if stored is None:
            return ()
        return newest_first(
            stored_summary(s.id, s.record, s.id == self.id, s.locked) for s in stored
        )

    async def read_saved_tasks(
        self, active_after: datetime | None
    ) -> tuple[SessionTasks, ...] | None:
        """Every other saved session's id with its tasks, only those active after
        ``active_after`` when given; none when they can't be listed, the first such failure
        since a listing worked reported, or when one's tasks can't be read."""
        saved = await self._listings.value(self._store.list_task_states(self.id, active_after))
        if saved is None:
            return None
        tasks = tuple((s.id, s.tasks) for s in saved if not isinstance(s.tasks, Unreadable))
        return tasks if len(tasks) == len(saved) else None

    async def read_saved_landings(self, prefix: str) -> tuple[Landing, ...] | None:
        """The other saved sessions' tasks that landed as a commit starting with ``prefix``; none
        when they can't be listed, the first such failure since a listing worked reported."""
        landings = await self._listings.value(self._store.list_landings(self.id, prefix))
        return None if landings is None else tuple(landings)

    def summary(
        self, tasks: tuple[TaskState, ...], spent: Usage, last_active: datetime | None
    ) -> SessionSummary:
        summary = tasks_summary(self.id, self.name, tasks, spent)
        return summary.model_copy(update={"current": True, "last_active": last_active})

    async def find_session(self, session_id: str) -> FoundSession:
        """Raises :class:`Refused` when there's no session ``session_id`` or it's unreadable; the
        open session and those deleted are told apart again once the saved ones are read."""
        if session_id == self.id:
            return LIVE_SESSION
        found = await self._found(session_id, _VIEW)
        if session_id in self._deleted:
            return DELETED_SESSION
        if session_id == self.id:
            return LIVE_SESSION
        return UNLISTED if found is None else SavedSession(found[1])

    async def rename_saved(self, session_id: str, name: str) -> bool:
        """Raises :class:`Refused` when the session can't be renamed; a failing save halts the
        session, and other store problems are reported."""
        renamed = await self._rename(_Renaming(session_id, name), resuming=False)
        if isinstance(renamed, StoreFailed):
            self._halt.fail(FailedWrite.SESSION_RECORD, renamed)
            return False
        return renamed

    async def _rename(self, renaming: _Renaming, resuming: bool) -> StoreFailed | bool:
        async with self._saving:
            if not resuming:
                self._halt.check()
            if renaming.session_id == self.id:
                raise Refused(INVALID, OPEN_UNRENAMABLE)
            found = await self._claimed(renaming.session_id, _RENAME)
            if found is None:
                return False
            try:
                error = await outcome(
                    self._store.save(found.model_copy(update={"name": renaming.name}))
                )
            finally:
                await self._release(self._store, renaming.session_id)
        if not isinstance(error, StoreFailed):
            return True
        self._failed_rename = renaming
        return error

    async def delete_saved(self, session_id: str) -> bool:
        """Raises :class:`Refused` when it's the session open here, another orbit has it open or
        the session is halted; store problems are reported."""
        async with self._saving:
            self._halt.check()
            if session_id == self.id:
                raise Refused(INVALID, OPEN_UNDELETABLE)
            if await self._claimed(session_id, _DELETE) is None:
                return False
            return await self._delete(self._store, session_id)

    async def _delete(self, store: SessionStore, session_id: str) -> bool:
        error = await outcome(store.delete(session_id))
        if isinstance(error, LockLeft):
            await self._publish(Notice(message=str(error)))
        elif isinstance(error, StoreFailed):
            await self._release(store, session_id)
            await self._publish(ErrorOccurred(code=SAVE_FAILED, message=str(error)))
            return False
        self._deleted.add(session_id)
        self._forget(session_id)
        return True

    async def open(self, session_id: str, load: Load) -> Opened | AlreadyOpen | None:
        """None when a store problem, reported, kept the session from opening. Raises
        :class:`Refused`, with no lock kept, when it's refused, by ``load`` too, once closed or
        while halted; the lock is let go of too if catching up fails or is cancelled."""
        async with self._saving:
            self._check_open()
            if session_id == self.id:
                return ALREADY_OPEN
            record = await self._claimed(session_id, _OPEN)
            if record is None:
                return None
            try:
                await self._catch_up()
                load(record)
            except BaseException:
                await self._release(self._store, record.id)
                raise
            left = self._become(record.id, record.name, record.created)
            self._locked = self.used = True
        return Opened(left, record)

    async def _claimed[T](self, session_id: str, action: _Action[T]) -> T | None:
        found = await self._found(session_id, action)
        if found is None:
            return None
        name, checked = found
        if not await self._claim(self._store, session_id, name, action.verb):
            return None
        if not action.reread:
            return checked
        try:
            return await self._reread(self._store, session_id, action)
        except BaseException:
            await self._release(self._store, session_id)
            raise

    async def _found[T](self, session_id: str, action: _Action[T]) -> tuple[str, T] | None:
        stored = await self._stored(session_id)
        if stored is None:
            return None
        if not stored:
            raise Refused(UNKNOWN, missing_message(session_id))
        [found] = stored
        checked = action.check(session_id, found.record, found.locked)
        if isinstance(checked, Refused):
            raise checked
        return record_name(session_id, found.record), checked

    async def _stored(self, only: str | None = None) -> list[StoredSession] | None:
        return await self._listings.value(self._store.list_sessions(only))

    async def _reread[T](self, store: SessionStore, session_id: str, action: _Action[T]) -> T:
        checked = action.check(session_id, await store.load(session_id), False)
        if isinstance(checked, Refused):
            raise checked
        return checked

    async def renew(self, name: str | None, commit: Commit) -> Left:
        """Raises :class:`Refused`, leaving the session open as it was, when ``commit`` is refused,
        once closed or while halted."""
        async with self._saving:
            self._check_open()
            commit()
            created = self._clock()
            named = session_name(name) or default_name(created)
            return self._become(self._new_id(), named, created)

    def _check_open(self) -> None:
        if self._closed:
            raise Refused(INVALID, STOPPING)
        self._halt.check()

    async def leave(self, left: Left, discard: bool) -> None:
        """Let go of the lock of the session ``left``, or delete that session if ``discard``; a
        store problem is reported, the lock let go of if the session can't be deleted."""
        if left.id is None:
            return
        if not discard:
            await self._release(self._store, left.id)
            return
        await self._delete(self._store, left.id)

    async def _claim(self, store: SessionStore, session_id: str, name: str, action: str) -> bool:
        acquired = await self._reported(store.acquire(session_id))
        if acquired is None:
            return False
        if not acquired:
            raise Refused(LOCKED, locked_message(name, action))
        return True

    def _become(self, session_id: str, name: str, created: datetime) -> Left:
        left = Left(self.id if self._locked else None)
        if left.id is None and not self._halt.halted:
            self._forget(self.id)
        self.id, self.name, self.created = session_id, name, created
        self.used, self._saved, self._locked = False, None, None
        self._unsaved_rows = NO_ROWS
        return left

    def retried(self, contents: Callable[[], Contents]) -> RecordRetry:
        return RecordRetry(self, contents)

    async def close(self) -> None:
        """Stop saving, and let go of the session's lock, or forget its logged events if it never
        took one, unless halted; a store problem is reported."""
        async with self._saving:
            self._closed = True
            if not self._locked:
                if not self._halt.halted:
                    self._forget(self.id)
                return
            await self._release(self._store, self.id)

    async def _release(self, store: SessionStore, session_id: str) -> None:
        await self._reported(store.release(session_id))

    async def _reported[T](self, call: Awaitable[T]) -> T | None:
        result = await outcome(call)
        if isinstance(result, StoreFailed):
            await self._publish(ErrorOccurred(code=SAVE_FAILED, message=str(result)))
            return None
        return result


@dataclass(frozen=True)
class RecordRetry:
    keeper: SessionKeeper
    contents: Callable[[], Contents]

    @property
    def write(self) -> FailedWrite:
        return FailedWrite.SESSION_RECORD

    async def retry(self) -> StoreFailed | None:
        return await self.keeper.retry(self.contents)
