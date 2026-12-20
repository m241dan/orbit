"""Saved sessions and their events' log in one SQLite database per user, keyed by workspace, and
a view of it for each workspace.

The database is ``orbit.db`` in the state directory, in WAL mode. One connection serves it, owned
by a single thread: every database call runs there, a statement or a transaction at a time, so a
caller that's cancelled while awaiting one never leaves the connection mid-transaction. The schema
and opening it are :mod:`sqlite_schema`'s, the events' log's statements :mod:`sqlite_log`'s, the
turns' usage :mod:`sqlite_usage`'s, the reports :mod:`sqlite_reports`'s, the batches
:mod:`sqlite_batches`', the pairs of tasks :mod:`sqlite_pairs`', and copying it to a backup
:mod:`sqlite_backup`'s; this module holds the sessions' and their tasks' rows', review counts',
merge holds' and schedules' last-fired times' statements, and runs them all on the database's
thread.

Session locks are :class:`SessionLocks` lock files in ``locks/<workspace id>`` in the state
directory, so that a crash leaves no stale lock behind.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from pathlib import Path
from typing import Self

from orbit.agent.application.ports import (
    LockLeft,
    ReadFailed,
    StorageFailed,
    StoredSession,
    StoreFailed,
)
from orbit.agent.domain.habitat_proofs import HabitatProof
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.pairs import Contract, PeerMessage, TaskPair, TaskRef, VersionedPair
from orbit.agent.domain.replay import LogBounds, LogPage, PagedRole
from orbit.agent.domain.reports import NewReport
from orbit.agent.domain.repository_state import (
    fired_json,
    knowledge_json,
    merge_holds_json,
    parse_fired,
    parse_knowledge,
    parse_merge_holds,
    parse_sampled,
    sampled_json,
)
from orbit.agent.domain.reviews import SuperReviewCount
from orbit.agent.domain.sessions import (
    SessionRecord,
    Unreadable,
    parse_record,
    record_json,
    task_json,
)
from orbit.agent.domain.task_rows import TaskRow, TaskRows
from orbit.agent.domain.usage_totals import UsageRow, UsageTotalsData
from orbit.agent.external import (
    sqlite_batches,
    sqlite_habitats,
    sqlite_log,
    sqlite_pairs,
    sqlite_reports,
    sqlite_usage,
)
from orbit.agent.external.moved_dirs import remove_moved_aside
from orbit.agent.external.session_locks import SessionLocks, check_session_id
from orbit.agent.external.sqlite_backup import copy_to, is_database_file
from orbit.agent.external.sqlite_errors import error_kind
from orbit.agent.external.sqlite_schema import (
    StoreError,
    open_database,
    open_existing,
    transaction,
)
from orbit.execution.cancelling import shielded
from orbit.protocol import EventEnvelope, PairState, ReportShown, ReportSummary
from orbit.protocol.batches import BatchSummary

DATABASE = "orbit.db"
LOCKS = "locks"
THREAD_PREFIX = "orbit-sqlite"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionRow:
    """A session's row: its ``id``, ``name`` and ``last_active`` time (empty when unknown), and
    its ``record``'s text."""

    id: str
    name: str
    last_active: str
    record: str


@dataclass(frozen=True)
class SavedText:
    """A saved session's text: its ``id``, its ``record``'s and its ``tasks``' rows', in run
    order."""

    id: str
    record: str
    tasks: tuple[str, ...]


@dataclass(frozen=True)
class NewRows:
    """Rows to save unless already saved: the sessions' ``rows`` and the ``review_count``, if
    any."""

    rows: tuple[SessionRow, ...]
    review_count: SuperReviewCount | None


_REVIEW_COLUMNS = "since_super, last_super_commit, super_reviews, sampled, knowledge"
"""The ``reviews`` table's columns holding a count, in :func:`_review_columns`' order."""


def _review_columns(count: SuperReviewCount) -> tuple[int, str | None, int, str, str]:
    """``count`` as the ``reviews`` table's ``since_super``, ``last_super_commit``,
    ``super_reviews``, ``sampled`` and ``knowledge``."""
    return (
        count.since_super,
        count.last_super_commit,
        count.super_reviews,
        sampled_json(count.sampled),
        knowledge_json(count.knowledge),
    )


def _task_columns(
    workspace: str, session_id: str, rows: Iterable[TaskRow]
) -> list[tuple[str, str, str, int, str]]:
    """``rows``, of the session ``session_id`` in the workspace ``workspace``, as the
    ``session_tasks`` table's columns."""
    return [
        (workspace, session_id, row.state.id, row.position, task_json(row.state)) for row in rows
    ]


def _grouped(tasks: Iterable[tuple[str, str]]) -> dict[str, tuple[str, ...]]:
    """The texts of ``tasks``, pairs of a session's id and a task's text, grouped by session;
    those of a session together, in order."""
    return {
        session_id: tuple(text for _, text in pairs)
        for session_id, pairs in groupby(tasks, key=lambda pair: pair[0])
    }


class SqliteStore:
    """The state directory's database, shared by every workspace an orbit serves: each
    workspace's saved sessions, events' log and review count are reached through its
    :meth:`workspace_view`, and the workspaces themselves through a ``WorkspaceRegistry``. It's
    also the :class:`UsageLedger` of every workspace's turns, the :class:`BatchStore` of the
    server's batches, and its :class:`PairStore` of pairs of tasks.

    Each stands for one orbit: the session locks it holds are its own, even against another
    ``SqliteStore`` in the same process. Open one with :meth:`open` and :meth:`close` it when
    done.
    """

    def __init__(self, state_dir: Path) -> None:
        self._database = state_dir / DATABASE
        self._state_dir = state_dir
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=THREAD_PREFIX)
        self._connection: sqlite3.Connection | None = None
        self._closed = False
        # The highest seq ever logged or reserved when it opened or was last read, or since.
        self._max_seq = 0
        # The bytes each workspace's sessions' logs hold, by its id, as read when it opened and
        # after each write to them since; written on the database's thread, read on any.
        self._log_sizes: dict[str, int] = {}
        # Each workspace's session locks, by its id, made as they're first used.
        self._locks: dict[str, SessionLocks] = {}

    @classmethod
    async def open(cls, state_dir: Path | str) -> Self:
        """The store in ``state_dir``, creating the directory and the database as needed.

        Raises :class:`StoreError`, naming the file, when the database can't be opened, is newer
        than this orbit, or can't be upgraded.
        """
        store = cls(Path(state_dir))
        try:
            await store._call(store._connect)
        except BaseException:
            await store.close()
            raise
        return store

    @classmethod
    async def open_for_backup(cls, state_dir: Path | str) -> Self:
        """The store in ``state_dir`` with its database opened as it stands, only to
        :meth:`backup` it: nothing is created, upgraded or registered.

        Raises :class:`StoreError`, naming the file, when the database isn't there or can't be
        opened.
        """
        store = cls(Path(state_dir))
        try:
            await store._call(store._connect_existing)
        except BaseException:
            await store.close()
            raise
        return store

    @property
    def state_dir(self) -> Path:
        """The state directory the database is in."""
        return self._state_dir

    def workspace_view(self, workspace_id: str) -> WorkspaceStore:
        """The saved sessions, events' log, review count and session locks of the workspace
        ``workspace_id``, in this store."""
        return WorkspaceStore(self, workspace_id)

    async def close(self) -> None:
        """Let go of this store's locks, and close the database once the calls in flight are
        done, leaving no thread running; once closed, it stays closed."""
        for locks in self._locks.values():
            locks.close()
        if not self._closed:
            self._closed = True
            self._executor.submit(self._disconnect)
        await shielded(asyncio.ensure_future(asyncio.to_thread(self._executor.shutdown)))

    async def run[T](self, message: str, function: Callable[[sqlite3.Connection], T]) -> T:
        """What ``function`` returns given the connection, run on the database's thread.

        Raises :class:`StoreError`, saying ``message`` and the database, when the database
        fails, as once the store is closed.
        """
        try:
            return await self._call(lambda: function(self._db))
        except sqlite3.Error as error:
            raise StoreError(self._message(message, error)) from error

    async def save(
        self, workspace: str, record: SessionRecord, changed: TaskRows | None = None
    ) -> None:
        """Save ``record`` in the workspace ``workspace``, and its tasks, each in a row of its
        own: every one, or, given ``changed``, only the rows it writes and removes."""
        check_session_id(record.id)
        message = f"Couldn't save the session {record.id} to"
        await self._or_raise(message, self._save, workspace, record, changed, write=True)

    async def load(self, workspace: str, session_id: str) -> SessionRecord | Unreadable:
        check_session_id(session_id)
        return await self._read_or(self._unreadable, self._load, workspace, session_id)

    async def sessions(self, workspace: str) -> list[StoredSession]:
        rows = await self._or_raise("Couldn't list the sessions in", self._rows, workspace)
        locks = self._locks_of(workspace)
        return await asyncio.to_thread(self._listed, workspace, locks, rows)

    async def delete(self, workspace: str, session_id: str) -> None:
        check_session_id(session_id)
        message = f"Couldn't delete the session {session_id} from"
        await self._or_raise(message, self._delete, workspace, session_id, write=True)
        locks = self._locks_of(workspace)
        try:
            await locks.remove(session_id)
        except StoreFailed as error:
            lock = locks.path(session_id)
            detail = error.__cause__ or error
            message = f"Deleted the session {session_id}, but couldn't remove its lock file {lock}"
            raise LockLeft(f"{message}: {detail}") from error

    def max_seq(self) -> int:
        """The highest ``seq`` ever logged or reserved, across workspaces, when the store opened
        or :meth:`latest_seq` last read it, or appended or reserved by it since; 0 when there's
        none."""
        return self._max_seq

    async def latest_seq(self) -> int:
        return await self._or_raise("Couldn't read the latest seq from", self._latest_seq)

    def log_size(self, workspace: str) -> int:
        """The bytes the logs of the workspace ``workspace``'s sessions hold, as the store last
        read them: when it opened, or after a write to them since; never waits for the
        database."""
        return self._log_sizes.get(workspace, 0)

    async def reserve(self, seq: int) -> None:
        message = f"Couldn't reserve the seq numbers up to {seq} in"
        await self._or_raise(message, self._reserve, seq, write=True)

    async def append(
        self, workspace: str, session_id: str, envelopes: Sequence[EventEnvelope]
    ) -> int:
        check_session_id(session_id)
        message = f"Couldn't save the events of the session {session_id} to"
        return await self._or_raise(
            message, self._append, workspace, session_id, envelopes, write=True
        )

    async def recent(self, workspace: str, session_id: str, limit: int) -> list[EventEnvelope]:
        """The last ``limit`` events logged of the session ``session_id`` in the workspace
        ``workspace`` of the types frontends show, oldest first, but for those of types this
        orbit doesn't know. Raises :class:`ReadFailed` when they can't be read, as when one of
        them isn't a valid envelope."""
        check_session_id(session_id)
        message = f"Couldn't read the events of the session {session_id} from"
        return await self._or_raise(
            message, self._log(sqlite_log.recent), workspace, session_id, limit
        )

    async def before(
        self,
        workspace: str,
        session_id: str,
        before_seq: int,
        limit: int,
        role: PagedRole | None,
    ) -> LogPage:
        """The page of the last ``limit`` events logged of the session ``session_id`` in the
        workspace ``workspace`` before ``before_seq`` of the types frontends show, oldest first,
        but for those of types this orbit doesn't know, and where earlier shown ones remain to
        be read from; only the ``role``'s events when one is given, read from a bounded part of
        the log, :data:`~orbit.agent.external.sqlite_log.ROLE_SCAN_ROWS` rows. Raises
        :class:`ReadFailed` when they can't be read, as when one of them isn't a valid
        envelope."""
        check_session_id(session_id)
        message = f"Couldn't read the events of the session {session_id} from"
        page = sqlite_log.PageAsked(before_seq, limit, role)
        return await self._or_raise(
            message, self._log(sqlite_log.before), workspace, session_id, page
        )

    async def read_role(self, workspace: str, session_id: str, role: str) -> PagedRole:
        """The role ``role`` as the log of the session ``session_id`` in the workspace
        ``workspace`` knows it: the ids of the agents its ``AgentStarted`` events started in it,
        and its oldest event naming it. Raises :class:`ReadFailed` when they can't be read."""
        check_session_id(session_id)
        message = f"Couldn't read the {role} of the session {session_id} from"
        return await self._or_raise(
            message, self._log(sqlite_log.read_role), workspace, session_id, role
        )

    async def after(self, workspace: str, session_id: str, after_seq: int) -> list[EventEnvelope]:
        """The events logged of the session ``session_id`` in the workspace ``workspace`` after
        ``after_seq``, oldest first, but for those of types this orbit doesn't know. Raises
        :class:`ReadFailed` when they can't be read, as when one of them isn't a valid
        envelope."""
        check_session_id(session_id)
        message = f"Couldn't read the events of the session {session_id} from"
        return await self._or_raise(
            message, self._log(sqlite_log.after), workspace, session_id, after_seq
        )

    async def bounds(self, workspace: str, session_id: str, since: int) -> LogBounds:
        """Where the log of the session ``session_id`` stands in the workspace ``workspace``'s,
        for a frontend that saw the events up to ``since``. Raises :class:`ReadFailed` when that
        can't be read."""
        check_session_id(session_id)
        message = f"Couldn't read where the session {session_id}'s log stands in"
        return await self._or_raise(
            message, self._log(sqlite_log.bounds), workspace, session_id, since
        )

    async def trim(self, workspace: str, session_id: str, limit: int, target: int) -> None:
        check_session_id(session_id)
        message = f"Couldn't trim the events of the session {session_id} in"
        await self._or_raise(message, self._trim, workspace, session_id, limit, target, write=True)

    async def trimmed(self, workspace: str, session_id: str) -> bool:
        check_session_id(session_id)
        message = f"Couldn't read whether the session {session_id}'s log was trimmed in"
        return await self._or_raise(message, self._log(sqlite_log.trimmed), workspace, session_id)

    async def forget(self, workspace: str, session_id: str) -> None:
        check_session_id(session_id)
        message = f"Couldn't delete the events of the session {session_id} from"
        await self._or_raise(message, self._forget, workspace, session_id, write=True)

    async def acquire(self, workspace: str, session_id: str) -> bool:
        """Lock the session ``session_id`` of the workspace ``workspace`` for this orbit;
        returns ``False`` when another running orbit has it locked.

        Raises :class:`StoreFailed` when the lock can't be taken, as once the store is closed.
        """
        return await self._locks_of(workspace).acquire(session_id)

    async def release(self, workspace: str, session_id: str) -> None:
        await self._locks_of(workspace).release(session_id)

    async def remove_locks(self, workspace: str) -> None:
        """Let go of the workspace ``workspace``'s session locks this store holds and remove
        their directory, moved aside first, for purging the workspace; raises ``OSError`` if it
        can't be removed."""
        locks = self._locks.pop(workspace, None)
        if locks is not None:
            locks.close()
        directory = self._lock_dir(workspace)
        await asyncio.to_thread(remove_moved_aside, directory)

    async def review_count(self, workspace: str) -> SuperReviewCount:
        message = "Couldn't read the review count from"
        return await self._or_raise(message, self._review_count, workspace)

    async def save_review_count(self, workspace: str, count: SuperReviewCount) -> None:
        message = "Couldn't save the review count to"
        await self._or_raise(message, self._save_review_count, workspace, count, write=True)

    async def fired_times(self, workspace: str) -> dict[str, datetime]:
        message = "Couldn't read the schedules' last-fired times from"
        return await self._or_raise(message, self._fired_times, workspace)

    async def save_fired_times(self, workspace: str, fired: Mapping[str, datetime]) -> None:
        message = "Couldn't save the schedules' last-fired times to"
        await self._or_raise(message, self._save_fired_times, workspace, fired, write=True)

    async def merge_holds(self, workspace: str) -> tuple[AnyHold, ...]:
        message = "Couldn't read the merge holds from"
        return await self._or_raise(message, self._merge_holds, workspace)

    async def save_merge_holds(self, workspace: str, holds: Sequence[AnyHold]) -> None:
        message = "Couldn't save the merge holds to"
        await self._or_raise(message, self._save_merge_holds, workspace, holds, write=True)

    async def record_moves(self, workspace: str) -> dict[str, str]:
        message = "Couldn't read the record moves from"
        return await self._or_raise(message, self._record_moves, workspace)

    async def save_record_moves(self, workspace: str, moves: Mapping[str, str]) -> None:
        message = "Couldn't save the record moves to"
        await self._or_raise(message, self._save_record_moves, workspace, moves, write=True)

    async def save_report(self, workspace: str, report: NewReport) -> int:
        message = "Couldn't save a report to"
        return await self._or_raise(
            message, self._log(sqlite_reports.save), workspace, report, write=True
        )

    async def reports(self, workspace: str) -> list[ReportSummary]:
        message = "Couldn't list the reports in"
        return await self._or_raise(message, self._log(sqlite_reports.listed), workspace)

    async def report(self, workspace: str, report_id: int) -> ReportShown | None:
        message = f"Couldn't read the report {report_id} from"
        return await self._or_raise(message, self._log(sqlite_reports.shown), workspace, report_id)

    async def delete_report(self, workspace: str, report_id: int) -> bool:
        message = f"Couldn't delete the report {report_id} from"
        return await self._or_raise(
            message, self._log(sqlite_reports.delete), workspace, report_id, write=True
        )

    async def load_habitat(self, workspace: str) -> HabitatRecord | None:
        message = "Couldn't read the habitat from"
        return await self._or_raise(message, self._log(sqlite_habitats.load), workspace)

    async def save_habitat(self, workspace: str, record: HabitatRecord) -> None:
        """Save ``record`` as the workspace ``workspace``'s habitat record. Raises
        :class:`StoreFailed`, writing nothing, when ``record`` is another workspace's, or a
        :class:`StorageFailed` when the database fails."""
        if record.workspace_id != workspace:
            raise StoreFailed(
                f"Won't save the habitat of the workspace {record.workspace_id} as the"
                f" workspace {workspace}'s"
            )
        message = "Couldn't save the habitat to"
        await self._or_raise(message, self._log(sqlite_habitats.save), record, write=True)

    async def save_habitat_proof(self, workspace: str, proof: HabitatProof) -> int:
        message = "Couldn't save a habitat proof to"
        return await self._or_raise(
            message, self._log(sqlite_habitats.save_proof), workspace, proof, write=True
        )

    async def save_batch(self, batch: BatchSummary) -> None:
        message = f"Couldn't save the batch {batch.name} to"
        await self._or_raise(message, self._log(sqlite_batches.save), batch, write=True)

    async def load_batch(self, name: str) -> BatchSummary | None:
        message = f"Couldn't read the batch {name} from"
        return await self._or_raise(message, self._log(sqlite_batches.load), name)

    async def list_batches(self) -> list[BatchSummary]:
        message = "Couldn't list the batches in"
        return await self._or_raise(message, self._log(sqlite_batches.listed))

    async def delete_batch(self, name: str) -> None:
        message = f"Couldn't delete the batch {name} from"
        await self._or_raise(message, self._log(sqlite_batches.delete), name, write=True)

    async def save_pair(self, pair: TaskPair) -> None:
        message = f"Couldn't save the pair {pair.id} to"
        await self._or_raise(message, self._log(sqlite_pairs.save_pair), pair, write=True)

    async def load_pair(self, pair_id: str) -> TaskPair | None:
        message = f"Couldn't read the pair {pair_id} from"
        return await self._or_raise(message, self._log(sqlite_pairs.load_pair), pair_id)

    async def find_pairs_of_workspace(
        self, workspace_id: str, states: Collection[PairState] | None = None
    ) -> list[TaskPair]:
        message = f"Couldn't find the pairs of the workspace {workspace_id} in"
        function = self._log(sqlite_pairs.find_pairs_of_workspace)
        return await self._or_raise(message, function, workspace_id, states)

    async def find_versioned_pairs_of_workspace(self, workspace_id: str) -> list[VersionedPair]:
        message = f"Couldn't find the pairs of the workspace {workspace_id} in"
        function = self._log(sqlite_pairs.find_versioned_pairs_of_workspace)
        return await self._or_raise(message, function, workspace_id)

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None:
        message = f"Couldn't find the pair of the task {task.task_id} in"
        return await self._or_raise(message, self._log(sqlite_pairs.find_pair_of_task), task)

    async def save_contract(self, contract: Contract) -> None:
        message = f"Couldn't save the contract {contract.id} version {contract.version} to"
        function = self._log(sqlite_pairs.save_contract)
        await self._or_raise(message, function, contract, write=True)

    async def save_counted_contract(self, contract: Contract, pair: TaskPair) -> None:
        message = (
            f"Couldn't save the contract {contract.id} version {contract.version}"
            f" and its pair {pair.id} to"
        )
        function = self._log(sqlite_pairs.save_counted_contract)
        await self._or_raise(message, function, contract, pair, write=True)

    async def load_contract(self, contract_id: str, version: int) -> Contract | None:
        message = f"Couldn't read the contract {contract_id} version {version} from"
        function = self._log(sqlite_pairs.load_contract)
        return await self._or_raise(message, function, contract_id, version)

    async def load_latest_contract(self, contract_id: str) -> Contract | None:
        message = f"Couldn't read the contract {contract_id} from"
        function = self._log(sqlite_pairs.load_latest_contract)
        return await self._or_raise(message, function, contract_id)

    async def add_peer_message(self, message: PeerMessage) -> None:
        failure = f"Couldn't save the peer message {message.id} to"
        await self._or_raise(failure, self._log(sqlite_pairs.add_message), message, write=True)

    async def add_counted_message(self, message: PeerMessage, pair: TaskPair) -> None:
        failure = f"Couldn't save the peer message {message.id} and its pair {pair.id} to"
        function = self._log(sqlite_pairs.add_counted_message)
        await self._or_raise(failure, function, message, pair, write=True)

    async def list_unread_messages(self, task: TaskRef) -> list[PeerMessage]:
        message = f"Couldn't read the peer messages to the task {task.task_id} from"
        return await self._or_raise(message, self._log(sqlite_pairs.list_unread), task)

    async def count_unread_messages(self, task: TaskRef) -> int:
        message = f"Couldn't count the peer messages to the task {task.task_id} in"
        return await self._or_raise(message, self._log(sqlite_pairs.count_unread), task)

    async def mark_messages_read(self, message_ids: list[str]) -> None:
        message = "Couldn't mark peer messages read in"
        function = self._log(sqlite_pairs.mark_read)
        await self._or_raise(message, function, message_ids, write=True)

    async def record(self, row: UsageRow) -> None:
        message = f"Couldn't record the usage of a turn in the session {row.session_id} in"
        await self._or_raise(message, self._log(sqlite_usage.record), row, write=True)

    async def totals(self, today_start: datetime) -> UsageTotalsData:
        message = "Couldn't add up the usage in"
        return await self._or_raise(message, self._log(sqlite_usage.totals), today_start)

    async def insert_new(
        self,
        workspace: str,
        reading: Callable[[], AbstractContextManager[NewRows]],
        committing: Callable[[], AbstractContextManager[None]],
    ) -> int:
        """Save, in the workspace ``workspace``, the session rows ``reading()`` gives whose ids
        aren't saved yet and, unless one is, its review count (if any), in one transaction
        committed inside ``committing()``, all while ``reading()`` is held, and rolled back if
        anything fails; returns how many sessions it saved.

        Raises :class:`StorageFailed` when the database fails, and whatever ``reading`` or
        ``committing`` raises.
        """
        message = "Couldn't import the sessions into"
        return await self._or_raise(
            message, self._insert_new, workspace, reading, committing, write=True
        )

    async def backup(self, target: Path) -> None:
        """Copy the database to ``target``, owner read-write, replacing any file there only once
        the copy is whole, with SQLite's online backup, which is safe while another orbit uses
        the database.

        Raises :class:`StoreError`, naming both files, when ``target`` is the database or one of
        its files, or when the copy fails, as once the store is closed, leaving ``target`` as it
        was.
        """
        try:
            await self._call(self._backup, target)
        except sqlite3.Error as error:
            raise StoreError(self._backup_failed(target, error)) from error

    async def _read_or[*A, T](
        self, fallback: Callable[[sqlite3.Error], T], function: Callable[[*A], T], *args: *A
    ) -> T:
        """What ``function(*args)`` returns, run on the database's thread, or what ``fallback``
        makes of the error, logged, when the database fails."""
        try:
            return await self._call(function, *args)
        except sqlite3.Error as error:
            logger.warning("Couldn't read from %s: %s", self._database, error)
            return fallback(error)

    async def _or_raise[*A, T](
        self, message: str, function: Callable[[*A], T], *args: *A, write: bool = False
    ) -> T:
        """What ``function(*args)`` returns, run on the database's thread.

        Raises, saying ``message`` and the database, when the database fails: a
        :class:`StorageFailed` when it's a ``write``, or else a :class:`ReadFailed`, as also
        when a read finds an event, batch, habitat, pair, contract or peer message that isn't
        valid.
        """
        try:
            return await self._call(function, *args)
        except sqlite3.Error as error:
            text = self._message(message, error)
            raise (self._failed(text, error) if write else ReadFailed(text)) from error
        except (
            sqlite_log.UndecodableEvent,
            sqlite_batches.UndecodableBatch,
            sqlite_habitats.UndecodableHabitat,
            sqlite_pairs.UndecodablePair,
        ) as error:
            raise ReadFailed(self._message(message, error)) from error

    def _message(self, message: str, error: Exception) -> str:
        """``message``, followed by the database and ``error``."""
        return f"{message} {self._database}: {error}"

    def _unreadable(self, error: sqlite3.Error) -> Unreadable:
        """Why a session can't be loaded when the database raised ``error``."""
        return Unreadable(self._message("it can't be read from", error))

    def _failed(self, message: str, error: sqlite3.Error) -> StorageFailed:
        """The failure, saying ``message``, of a write to the database that raised ``error``."""
        return StorageFailed(message, str(self._database), str(error), error_kind(error))

    async def _call[*A, T](self, function: Callable[[*A], T], *args: *A) -> T:
        """What ``function(*args)`` returns, run on the database's thread.

        Raises ``sqlite3.ProgrammingError`` once the store is closed, so that callers answer as
        for any database that can't be used.
        """
        if self._closed:
            raise sqlite3.ProgrammingError("the store is closed")
        return await asyncio.wrap_future(self._executor.submit(function, *args))

    @property
    def _db(self) -> sqlite3.Connection:
        """The open connection; only on the database's thread."""
        assert self._connection is not None, "The store isn't open."
        return self._connection

    def _log[*A, T](self, function: Callable[[sqlite3.Connection, *A], T]) -> Callable[[*A], T]:
        """``function`` of :mod:`sqlite_log`, :mod:`sqlite_usage`, :mod:`sqlite_reports`,
        :mod:`sqlite_batches`, :mod:`sqlite_habitats` or :mod:`sqlite_pairs`, given the open
        connection; only on the database's thread."""
        return lambda *args: function(self._db, *args)

    def _locks_of(self, workspace: str) -> SessionLocks:
        """The workspace ``workspace``'s session locks, made if they aren't yet: closed, taking
        none, once the store is."""
        if workspace not in self._locks:
            locks = SessionLocks(self._lock_dir(workspace))
            if self._closed:
                locks.close()
            self._locks[workspace] = locks
        return self._locks[workspace]

    def _lock_dir(self, workspace: str) -> Path:
        """The directory of the workspace ``workspace``'s session locks."""
        return self._state_dir / LOCKS / workspace

    def _connect(self) -> None:
        self._connection = open_database(self._database)
        self._max_seq = sqlite_log.max_seq(self._connection)
        self._log_sizes = sqlite_log.log_sizes(self._connection)

    def _connect_existing(self) -> None:
        self._connection = open_existing(self._database)

    def _backup(self, target: Path) -> None:
        if is_database_file(target, self._database):
            message = (
                f"Won't back up the database {self._database} onto itself: {target} is the"
                " database or one of its files."
            )
            raise StoreError(message)
        try:
            copy_to(self._db, target)
        except (OSError, sqlite3.Error) as error:
            raise StoreError(self._backup_failed(target, error)) from error

    def _backup_failed(self, target: Path, error: Exception) -> str:
        """Why the database couldn't be backed up to ``target`` when ``error`` was raised."""
        return f"Couldn't back up the database {self._database} to {target}: {error}"

    def _disconnect(self) -> None:
        if self._connection is not None:
            self._connection.close()

    def _save(self, workspace: str, record: SessionRecord, changed: TaskRows | None) -> None:
        with transaction(self._db):
            self._db.execute(
                """INSERT INTO sessions (workspace_id, id, name, last_active, record)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (workspace_id, id) DO UPDATE SET
                    name = excluded.name, last_active = excluded.last_active,
                    record = excluded.record
                """,
                (
                    workspace,
                    record.id,
                    record.name,
                    record.last_active.isoformat(),
                    record_json(record),
                ),
            )
            if changed is None:
                self._replace_tasks(workspace, record)
            else:
                self._change_tasks(workspace, record.id, changed)

    def _replace_tasks(self, workspace: str, record: SessionRecord) -> None:
        """Make ``record``'s tasks those saved with it, each in its row."""
        self._db.execute(
            "DELETE FROM session_tasks WHERE workspace_id = ? AND session_id = ?",
            (workspace, record.id),
        )
        rows = (TaskRow(position, state) for position, state in enumerate(record.tasks))
        self._db.executemany(
            """INSERT INTO session_tasks (workspace_id, session_id, task_id, position, task)
            VALUES (?, ?, ?, ?, ?)""",
            _task_columns(workspace, record.id, rows),
        )

    def _change_tasks(self, workspace: str, session_id: str, changed: TaskRows) -> None:
        """Write the rows of the session ``session_id``'s tasks ``changed`` writes, set the
        positions of those it moves alone, and delete those it removes."""
        self._db.executemany(
            """INSERT INTO session_tasks (workspace_id, session_id, task_id, position, task)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (workspace_id, session_id, task_id) DO UPDATE SET
                position = excluded.position, task = excluded.task""",
            _task_columns(workspace, session_id, changed.written.values()),
        )
        self._db.executemany(
            """UPDATE session_tasks SET position = ?
            WHERE workspace_id = ? AND session_id = ? AND task_id = ?""",
            [
                (position, workspace, session_id, task_id)
                for task_id, position in changed.moved.items()
            ],
        )
        self._db.executemany(
            """DELETE FROM session_tasks
            WHERE workspace_id = ? AND session_id = ? AND task_id = ?""",
            [(workspace, session_id, task_id) for task_id in changed.removed],
        )

    def _insert_new(
        self,
        workspace: str,
        reading: Callable[[], AbstractContextManager[NewRows]],
        committing: Callable[[], AbstractContextManager[None]],
    ) -> int:
        with reading() as new, transaction(self._db, committing):
            saved = sum(self._insert_row(workspace, row) for row in new.rows)
            if new.review_count is not None:
                self._db.execute(
                    f"""INSERT INTO reviews (workspace_id, {_REVIEW_COLUMNS})
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (workspace_id) DO NOTHING""",
                    (workspace, *_review_columns(new.review_count)),
                )
        return saved

    def _insert_row(self, workspace: str, row: SessionRow) -> int:
        """Save ``row`` unless its id is saved; returns how many rows it saved."""
        cursor = self._db.execute(
            """INSERT INTO sessions (workspace_id, id, name, last_active, record)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (workspace_id, id) DO NOTHING""",
            (workspace, row.id, row.name, row.last_active, row.record),
        )
        return cursor.rowcount

    def _load(self, workspace: str, session_id: str) -> SessionRecord | Unreadable:
        row = self._db.execute(
            "SELECT record FROM sessions WHERE workspace_id = ? AND id = ?",
            (workspace, session_id),
        ).fetchone()
        if row is None:
            return Unreadable("it isn't saved")
        tasks = self._db.execute(
            """SELECT task FROM session_tasks WHERE workspace_id = ? AND session_id = ?
            ORDER BY position""",
            (workspace, session_id),
        )
        return parse_record(str(row[0]), [str(text) for (text,) in tasks])

    def _rows(self, workspace: str) -> list[SavedText]:
        rows = self._db.execute(
            "SELECT id, record FROM sessions WHERE workspace_id = ? ORDER BY id",
            (workspace,),
        ).fetchall()
        tasks = self._db.execute(
            """SELECT session_id, task FROM session_tasks WHERE workspace_id = ?
            ORDER BY session_id, position""",
            (workspace,),
        )
        grouped = _grouped((str(session_id), str(text)) for session_id, text in tasks)
        return [
            SavedText(str(session_id), str(text), grouped.get(str(session_id), ()))
            for session_id, text in rows
        ]

    def _append(self, workspace: str, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        """Add ``envelopes`` to the session ``session_id``'s log, but for those whose ``seq`` it
        holds already; returns how many it added."""
        added, highest = sqlite_log.append(self._db, workspace, session_id, envelopes)
        self._max_seq = max(self._max_seq, highest)
        self._read_log_size(workspace)
        return added

    def _trim(self, workspace: str, session_id: str, limit: int, target: int) -> None:
        sqlite_log.trim(self._db, workspace, session_id, limit, target)
        self._read_log_size(workspace)

    def _read_log_size(self, workspace: str) -> None:
        """Read again the bytes the logs of the workspace ``workspace``'s sessions hold, counted
        in :meth:`log_size` from then on; when the database fails, keep the size last read and
        log why, since the write it follows has committed."""
        try:
            self._log_sizes[workspace] = sqlite_log.log_size(self._db, workspace)
        except sqlite3.Error as error:
            message = "Couldn't read the size of the workspace %s's logs from %s: %s"
            logger.warning(message, workspace, self._database, error)

    def _reserve(self, seq: int) -> None:
        """Raise the mark to ``seq``, counted in :meth:`max_seq` from then on."""
        sqlite_log.reserve(self._db, seq)
        self._max_seq = max(self._max_seq, seq)

    def _latest_seq(self) -> int:
        """The highest ``seq`` ever logged or reserved now, counted in :meth:`max_seq` from then
        on."""
        self._max_seq = max(self._max_seq, sqlite_log.max_seq(self._db))
        return self._max_seq

    def _forget(self, workspace: str, session_id: str) -> None:
        with transaction(self._db):
            sqlite_log.forget_log(self._db, workspace, session_id)
        self._read_log_size(workspace)

    def _delete(self, workspace: str, session_id: str) -> None:
        with transaction(self._db):
            sqlite_log.forget_log(self._db, workspace, session_id)
            self._db.execute(
                "DELETE FROM session_tasks WHERE workspace_id = ? AND session_id = ?",
                (workspace, session_id),
            )
            self._db.execute(
                "DELETE FROM sessions WHERE workspace_id = ? AND id = ?",
                (workspace, session_id),
            )
        self._read_log_size(workspace)

    def _review_count(self, workspace: str) -> SuperReviewCount:
        row = self._db.execute(
            f"SELECT {_REVIEW_COLUMNS} FROM reviews WHERE workspace_id = ?", (workspace,)
        ).fetchone()
        if row is None:
            return SuperReviewCount()
        since_super, last, super_reviews, sampled, knowledge = row
        last_commit = None if last is None else str(last)
        return SuperReviewCount(
            int(since_super),
            last_commit,
            int(super_reviews),
            parse_sampled(str(sampled)),
            parse_knowledge(str(knowledge)),
        )

    def _save_review_count(self, workspace: str, count: SuperReviewCount) -> None:
        self._db.execute(
            f"""INSERT INTO reviews (workspace_id, {_REVIEW_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (workspace_id) DO UPDATE SET
            since_super = excluded.since_super, last_super_commit = excluded.last_super_commit,
            super_reviews = excluded.super_reviews, sampled = excluded.sampled,
            knowledge = excluded.knowledge""",
            (workspace, *_review_columns(count)),
        )

    def _merge_holds(self, workspace: str) -> tuple[AnyHold, ...]:
        row = self._db.execute(
            "SELECT merge_holds FROM reviews WHERE workspace_id = ?", (workspace,)
        ).fetchone()
        return () if row is None else parse_merge_holds(str(row[0]))

    def _save_merge_holds(self, workspace: str, holds: Sequence[AnyHold]) -> None:
        # Beside the review count, which starts at none if this saves the row first.
        self._db.execute(
            """INSERT INTO reviews (workspace_id, since_super, merge_holds) VALUES (?, 0, ?)
            ON CONFLICT (workspace_id) DO UPDATE SET merge_holds = excluded.merge_holds""",
            (workspace, merge_holds_json(holds)),
        )

    def _fired_times(self, workspace: str) -> dict[str, datetime]:
        row = self._db.execute(
            "SELECT fired FROM reviews WHERE workspace_id = ?", (workspace,)
        ).fetchone()
        return {} if row is None else parse_fired(str(row[0]))

    def _save_fired_times(self, workspace: str, fired: Mapping[str, datetime]) -> None:
        # Beside the review count, which starts at none if this saves the row first.
        self._db.execute(
            """INSERT INTO reviews (workspace_id, since_super, fired) VALUES (?, 0, ?)
            ON CONFLICT (workspace_id) DO UPDATE SET fired = excluded.fired""",
            (workspace, fired_json(fired)),
        )

    def _record_moves(self, workspace: str) -> dict[str, str]:
        rows = self._db.execute(
            "SELECT old_path, new_path FROM record_moves WHERE workspace_id = ?", (workspace,)
        ).fetchall()
        return {str(old): str(new) for old, new in rows}

    def _save_record_moves(self, workspace: str, moves: Mapping[str, str]) -> None:
        self._db.executemany(
            """INSERT INTO record_moves (workspace_id, old_path, new_path) VALUES (?, ?, ?)
            ON CONFLICT (workspace_id, old_path) DO UPDATE SET new_path = excluded.new_path""",
            [(workspace, old, new) for old, new in moves.items()],
        )

    def _listed(
        self, workspace: str, locks: SessionLocks, rows: list[SavedText]
    ) -> list[StoredSession]:
        """The sessions of the workspace ``workspace`` saved as ``rows``, each marked locked when
        another orbit holds it in ``locks``.

        Raises :class:`ReadFailed` when the locks can't be checked.
        """
        try:
            self._lock_dir(workspace).mkdir(parents=True, exist_ok=True)
            with locks.checking():
                return [
                    StoredSession(
                        row.id, parse_record(row.record, row.tasks), locks.held_elsewhere(row.id)
                    )
                    for row in rows
                ]
        except OSError as error:
            message = f"Couldn't list the sessions in {self._database}: their locks can't be"
            raise ReadFailed(f"{message} checked: {error}") from error


class WorkspaceStore:
    """The saved sessions, events' log, review count and session locks of the workspace
    ``workspace_id`` in the shared ``store``, as a :class:`SessionStore` sees them: every call
    goes to the store, scoped to the workspace, but for the highest ``seq``, which is the
    store's across workspaces. Closing the store closes it."""

    def __init__(self, store: SqliteStore, workspace_id: str) -> None:
        self._store = store
        self._id = workspace_id

    @property
    def workspace_id(self) -> str:
        """The id of the workspace this is a view of."""
        return self._id

    @property
    def ledger(self) -> SqliteStore:
        """Where turns' usage is recorded: the store, shared by every workspace."""
        return self._store

    async def save(self, record: SessionRecord, changed: TaskRows | None = None) -> None:
        await self._store.save(self._id, record, changed)

    async def load(self, session_id: str) -> SessionRecord | Unreadable:
        return await self._store.load(self._id, session_id)

    async def sessions(self) -> list[StoredSession]:
        return await self._store.sessions(self._id)

    async def delete(self, session_id: str) -> None:
        await self._store.delete(self._id, session_id)

    def max_seq(self) -> int:
        """The highest ``seq`` ever logged or reserved, across workspaces, as the store knows
        it."""
        return self._store.max_seq()

    async def latest_seq(self) -> int:
        return await self._store.latest_seq()

    def log_size(self) -> int:
        """The bytes the logs of this workspace's sessions hold, as the store knows them."""
        return self._store.log_size(self._id)

    async def reserve(self, seq: int) -> None:
        await self._store.reserve(seq)

    async def append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        return await self._store.append(self._id, session_id, envelopes)

    async def recent(self, session_id: str, limit: int) -> list[EventEnvelope]:
        return await self._store.recent(self._id, session_id, limit)

    async def before(
        self, session_id: str, before_seq: int, limit: int, role: PagedRole | None = None
    ) -> LogPage:
        return await self._store.before(self._id, session_id, before_seq, limit, role)

    async def read_role(self, session_id: str, role: str) -> PagedRole:
        return await self._store.read_role(self._id, session_id, role)

    async def after(self, session_id: str, after_seq: int) -> list[EventEnvelope]:
        return await self._store.after(self._id, session_id, after_seq)

    async def bounds(self, session_id: str, since: int) -> LogBounds:
        return await self._store.bounds(self._id, session_id, since)

    async def trim(self, session_id: str, limit: int, target: int) -> None:
        await self._store.trim(self._id, session_id, limit, target)

    async def trimmed(self, session_id: str) -> bool:
        return await self._store.trimmed(self._id, session_id)

    async def forget(self, session_id: str) -> None:
        await self._store.forget(self._id, session_id)

    async def acquire(self, session_id: str) -> bool:
        return await self._store.acquire(self._id, session_id)

    async def release(self, session_id: str) -> None:
        await self._store.release(self._id, session_id)

    async def review_count(self) -> SuperReviewCount:
        return await self._store.review_count(self._id)

    async def save_review_count(self, count: SuperReviewCount) -> None:
        await self._store.save_review_count(self._id, count)

    async def fired_times(self) -> dict[str, datetime]:
        return await self._store.fired_times(self._id)

    async def save_fired_times(self, fired: Mapping[str, datetime]) -> None:
        await self._store.save_fired_times(self._id, fired)

    async def merge_holds(self) -> tuple[AnyHold, ...]:
        return await self._store.merge_holds(self._id)

    async def save_merge_holds(self, holds: Sequence[AnyHold]) -> None:
        await self._store.save_merge_holds(self._id, holds)

    async def record_moves(self) -> dict[str, str]:
        return await self._store.record_moves(self._id)

    async def save_record_moves(self, moves: Mapping[str, str]) -> None:
        await self._store.save_record_moves(self._id, moves)

    async def save_report(self, report: NewReport) -> int:
        return await self._store.save_report(self._id, report)

    async def reports(self) -> list[ReportSummary]:
        return await self._store.reports(self._id)

    async def report(self, report_id: int) -> ReportShown | None:
        return await self._store.report(self._id, report_id)

    async def delete_report(self, report_id: int) -> bool:
        return await self._store.delete_report(self._id, report_id)

    async def load_habitat(self) -> HabitatRecord | None:
        return await self._store.load_habitat(self._id)

    async def save_habitat(self, record: HabitatRecord) -> None:
        await self._store.save_habitat(self._id, record)

    async def save_habitat_proof(self, proof: HabitatProof) -> int:
        return await self._store.save_habitat_proof(self._id, proof)

    async def insert_new(
        self,
        reading: Callable[[], AbstractContextManager[NewRows]],
        committing: Callable[[], AbstractContextManager[None]],
    ) -> int:
        """As :meth:`SqliteStore.insert_new`, in this workspace."""
        return await self._store.insert_new(self._id, reading, committing)
