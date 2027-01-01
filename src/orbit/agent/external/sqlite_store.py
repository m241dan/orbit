import asyncio
import logging
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Self

from orbit.agent.application.ports import (
    LockLeft,
    ReadFailed,
    SavedTasks,
    StorageFailed,
    StoredSession,
    StoreFailed,
)
from orbit.agent.domain.finding_details import FindingDetail, KeptFinding
from orbit.agent.domain.finding_list import Landing
from orbit.agent.domain.habitat_proofs import HabitatProof
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.pairs import Contract, PeerMessage, TaskPair, TaskRef, VersionedPair
from orbit.agent.domain.proofs import (
    FindingKey,
    OfferedCommand,
    Proof,
    ProofFiling,
    ProofRecordState,
    StoredProof,
)
from orbit.agent.domain.recipes import RecipeImage
from orbit.agent.domain.replay import LogBounds, LogPage, PagedRole, PageLimit, SizedEvent
from orbit.agent.domain.reports import NewReport
from orbit.agent.domain.reviews import SuperReviewCount
from orbit.agent.domain.scenario_history import ScenarioStep
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    StoredScenario,
)
from orbit.agent.domain.sessions import SessionRecord, Unreadable, parse_record, parse_tasks
from orbit.agent.domain.task_rows import TaskRows
from orbit.agent.domain.turn_memory import TurnMemory
from orbit.agent.domain.usage_totals import SpendFill, UsageRow, UsageTotalsData
from orbit.agent.external import (
    sqlite_background_findings,
    sqlite_batches,
    sqlite_finding_details,
    sqlite_habitats,
    sqlite_log,
    sqlite_pairs,
    sqlite_proofs,
    sqlite_recipe_images,
    sqlite_reports,
    sqlite_reviews,
    sqlite_scenarios,
    sqlite_sessions,
    sqlite_turn_memory,
    sqlite_usage,
)
from orbit.agent.external.moved_dirs import remove_moved_aside
from orbit.agent.external.session_locks import SessionLocks, check_session_id
from orbit.agent.external.sqlite_backup import copy_to, is_database_file
from orbit.agent.external.sqlite_errors import error_kind
from orbit.agent.external.sqlite_schema import StoreError, open_database, open_existing
from orbit.agent.external.sqlite_sessions import SavedText
from orbit.execution.cancelling import shielded
from orbit.protocol import EventEnvelope, PairState, ReportShown, ReportSummary
from orbit.protocol.batches import BatchSummary
from orbit.protocol.scenarios import name_scenario
from orbit.wording import word_error, word_os_error

DATABASE = "orbit.db"
LOCKS = "locks"
THREAD_PREFIX = "orbit-sqlite"

logger = logging.getLogger(__name__)


class SqliteStore:
    """The database in ``state_dir``, owned by one thread that runs every call a statement or a
    transaction at a time, so a caller cancelled while awaiting one never leaves it
    mid-transaction. Its session locks are its own, even against another store in the same
    process; :meth:`close` it when done.
    """

    def __init__(self, state_dir: Path) -> None:
        self._database = state_dir / DATABASE
        self._state_dir = state_dir
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=THREAD_PREFIX)
        self._connection: sqlite3.Connection | None = None
        self._closed = False
        self._high_water_seq = 0
        self._log_sizes_by_workspace: dict[str, int] = {}
        self._locks_by_workspace: dict[str, SessionLocks] = {}

    @classmethod
    async def open(cls, state_dir: Path | str) -> Self:
        """Raises :class:`StoreError`, naming the file, when the database can't be opened, is
        newer than this orbit, or can't be upgraded."""
        store = cls(Path(state_dir))
        try:
            await store._call(store._connect)
        except BaseException:
            await store.close()
            raise
        return store

    @classmethod
    async def open_for_backup(cls, state_dir: Path | str) -> Self:
        """The store in ``state_dir``, its database opened as it stands, creating, upgrading and
        registering nothing. Raises :class:`StoreError` when the database isn't there or can't
        be opened."""
        store = cls(Path(state_dir))
        try:
            await store._call(store._connect_existing)
        except BaseException:
            await store.close()
            raise
        return store

    @property
    def state_dir(self) -> Path:
        return self._state_dir

    def workspace_view(self, workspace_id: str) -> WorkspaceStore:
        return WorkspaceStore(self, workspace_id)

    async def close(self) -> None:
        """Let go of this store's locks, and close the database once the calls in flight are
        done, leaving no thread running; once closed, it stays closed."""
        for locks in self._locks_by_workspace.values():
            locks.close()
        if not self._closed:
            self._closed = True
            self._executor.submit(self._disconnect)
        await shielded(asyncio.ensure_future(asyncio.to_thread(self._executor.shutdown)))

    async def run[T](self, message: str, function: Callable[[sqlite3.Connection], T]) -> T:
        """Raises :class:`StoreError`, saying ``message`` and the database, when the database
        fails, as once the store is closed."""
        try:
            return await self._call(lambda: function(self._db))
        except sqlite3.Error as error:
            raise StoreError(self._message(message, error)) from error

    def max_seq(self) -> int:
        """The highest ``seq`` logged or reserved across workspaces as the store read it on
        opening or in the last :meth:`latest_seq`, or as it wrote it since."""
        return self._high_water_seq

    async def latest_seq(self) -> int:
        return await self.run_or_raise("Couldn't read the latest seq from", self._latest_seq)

    async def reserve(self, seq: int) -> None:
        message = f"Couldn't reserve the seq numbers up to {seq} in"
        await self.run_or_raise(message, self._reserve, seq, write=True)

    async def remove_locks(self, workspace: str) -> None:
        """Let go of the workspace ``workspace``'s session locks and remove their directory,
        moved aside first. Raises ``OSError`` when it can't be removed."""
        locks = self._locks_by_workspace.pop(workspace, None)
        if locks is not None:
            locks.close()
        directory = self.find_lock_dir(workspace)
        await asyncio.to_thread(remove_moved_aside, directory)

    async def save_batch(self, batch: BatchSummary) -> None:
        message = f"Couldn't save the batch {batch.name} to"
        await self.run_or_raise(message, self.on_connection(sqlite_batches.save), batch, write=True)

    async def list_batches(self) -> list[BatchSummary]:
        message = "Couldn't list the batches in"
        return await self.run_or_raise(message, self.on_connection(sqlite_batches.list_batches))

    async def delete_batch(self, name: str) -> None:
        message = f"Couldn't delete the batch {name} from"
        await self.run_or_raise(
            message, self.on_connection(sqlite_batches.delete), name, write=True
        )

    async def list_reported_findings(self, workspace_id: str, set_name: str) -> frozenset[str]:
        message = f"Couldn't list the findings the set {set_name} reported in"
        function = self.on_connection(sqlite_background_findings.list_reported)
        return await self.run_or_raise(message, function, workspace_id, set_name)

    async def mark_findings_reported(
        self, workspace_id: str, set_name: str, keys: Collection[str], at: datetime
    ) -> None:
        message = f"Couldn't mark the findings of the set {set_name} reported in"
        function = self.on_connection(sqlite_background_findings.mark_reported)
        await self.run_or_raise(message, function, workspace_id, set_name, keys, at, write=True)

    async def forget_findings(
        self, workspace_id: str, set_name: str, keys: Collection[str]
    ) -> None:
        message = f"Couldn't forget the findings of the set {set_name} in"
        function = self.on_connection(sqlite_background_findings.forget)
        await self.run_or_raise(message, function, workspace_id, set_name, keys, write=True)

    async def save_pair(self, pair: TaskPair) -> None:
        message = f"Couldn't save the pair {pair.id} to"
        await self.run_or_raise(
            message, self.on_connection(sqlite_pairs.save_pair), pair, write=True
        )

    async def load_pair(self, pair_id: str) -> TaskPair | None:
        message = f"Couldn't read the pair {pair_id} from"
        return await self.run_or_raise(message, self.on_connection(sqlite_pairs.load_pair), pair_id)

    async def find_pairs_of_workspace(
        self, workspace_id: str, states: Collection[PairState]
    ) -> list[TaskPair]:
        message = f"Couldn't find the pairs of the workspace {workspace_id} in"
        function = self.on_connection(sqlite_pairs.find_pairs_of_workspace)
        return await self.run_or_raise(message, function, workspace_id, states)

    async def find_versioned_pairs_of_workspace(self, workspace_id: str) -> list[VersionedPair]:
        message = f"Couldn't find the pairs of the workspace {workspace_id} in"
        function = self.on_connection(sqlite_pairs.find_versioned_pairs_of_workspace)
        return await self.run_or_raise(message, function, workspace_id)

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None:
        message = f"Couldn't find the pair of the task {task.task_id} in"
        return await self.run_or_raise(
            message, self.on_connection(sqlite_pairs.find_pair_of_task), task
        )

    async def save_contract(self, contract: Contract) -> None:
        message = f"Couldn't save the contract {contract.id} version {contract.version} to"
        function = self.on_connection(sqlite_pairs.save_contract)
        await self.run_or_raise(message, function, contract, write=True)

    async def save_counted_contract(self, contract: Contract, pair: TaskPair) -> None:
        message = (
            f"Couldn't save the contract {contract.id} version {contract.version}"
            f" and its pair {pair.id} to"
        )
        function = self.on_connection(sqlite_pairs.save_counted_contract)
        await self.run_or_raise(message, function, contract, pair, write=True)

    async def load_contract(self, contract_id: str, version: int) -> Contract | None:
        message = f"Couldn't read the contract {contract_id} version {version} from"
        function = self.on_connection(sqlite_pairs.load_contract)
        return await self.run_or_raise(message, function, contract_id, version)

    async def load_latest_contract(self, contract_id: str) -> Contract | None:
        message = f"Couldn't read the contract {contract_id} from"
        function = self.on_connection(sqlite_pairs.load_latest_contract)
        return await self.run_or_raise(message, function, contract_id)

    async def add_peer_message(self, message: PeerMessage) -> None:
        failure = f"Couldn't save the peer message {message.id} to"
        await self.run_or_raise(
            failure, self.on_connection(sqlite_pairs.add_message), message, write=True
        )

    async def add_counted_message(self, message: PeerMessage, pair: TaskPair) -> None:
        failure = f"Couldn't save the peer message {message.id} and its pair {pair.id} to"
        function = self.on_connection(sqlite_pairs.add_counted_message)
        await self.run_or_raise(failure, function, message, pair, write=True)

    async def list_unread_messages(self, task: TaskRef) -> list[PeerMessage]:
        message = f"Couldn't read the peer messages to the task {task.task_id} from"
        return await self.run_or_raise(message, self.on_connection(sqlite_pairs.list_unread), task)

    async def count_unread_messages(self, task: TaskRef) -> int:
        message = f"Couldn't count the peer messages to the task {task.task_id} in"
        return await self.run_or_raise(message, self.on_connection(sqlite_pairs.count_unread), task)

    async def mark_messages_read(self, message_ids: list[str]) -> None:
        message = "Couldn't mark peer messages read in"
        function = self.on_connection(sqlite_pairs.mark_read)
        await self.run_or_raise(message, function, message_ids, write=True)

    async def record(self, row: UsageRow) -> None:
        message = f"Couldn't record the usage of a turn in the session {row.session_id} in"
        await self.run_or_raise(message, self.on_connection(sqlite_usage.record), row, write=True)

    async def fill_spend(self, fill: SpendFill) -> UsageRow | None:
        message = f"Couldn't record the earlier usage of the session {fill.session_id} in"
        function = self.on_connection(sqlite_usage.fill_spend)
        return await self.run_or_raise(message, function, fill, write=True)

    async def read_usage_totals(self, today_start: datetime) -> UsageTotalsData:
        message = "Couldn't add up the usage in"
        return await self.run_or_raise(
            message, self.on_connection(sqlite_usage.read_usage_totals), today_start
        )

    async def record_turn_memory(self, memory: TurnMemory, kept: int) -> None:
        message = f"Couldn't record the memory a turn of the {memory.role} used in"
        function = self.on_connection(sqlite_turn_memory.record)
        await self.run_or_raise(message, function, memory, kept, write=True)

    async def list_turn_memory(self, workspace_ids: Collection[str]) -> list[TurnMemory]:
        message = "Couldn't list the memory turns used in"
        function = self.on_connection(sqlite_turn_memory.list_turns)
        return await self.run_or_raise(message, function, workspace_ids)

    async def backup(self, target: Path) -> None:
        """Copy the database to ``target`` with SQLite's online backup, safe while another orbit
        uses it, replacing any file there only once the copy is whole. Raises
        :class:`StoreError` when ``target`` is the database or one of its files, or when the
        copy fails, as once the store is closed, leaving ``target`` as it was.
        """
        try:
            await self._call(self._backup, target)
        except sqlite3.Error as error:
            raise StoreError(self._backup_failed(target, word_error(error))) from error

    @property
    def database(self) -> Path:
        return self._database

    async def read_or[*A, T](
        self, fallback: Callable[[sqlite3.Error], T], function: Callable[[*A], T], *args: *A
    ) -> T:
        """Run ``function`` with ``args`` on the store's thread, logging a database failure and
        returning what ``fallback`` makes of it instead of raising."""
        try:
            return await self._call(function, *args)
        except sqlite3.Error as error:
            logger.warning("Couldn't read from %s: %s", self._database, error)
            return fallback(error)

    async def run_or_raise[*A, T](
        self, message: str, function: Callable[[*A], T], *args: *A, write: bool = False
    ) -> T:
        """Run ``function`` with ``args`` on the store's thread. Raises :class:`StorageFailed`
        for a failed write, and :class:`ReadFailed` for a failed read or a row that can't be
        decoded, each saying ``message`` and the database."""
        try:
            return await self._call(function, *args)
        except sqlite3.Error as error:
            text = self._message(message, error)
            raise (self._failed(text, error) if write else ReadFailed(text)) from error
        except (
            sqlite_log.UndecodableEvent,
            sqlite_habitats.UndecodableHabitat,
            sqlite_pairs.UndecodablePair,
            sqlite_proofs.UndecodableProof,
            sqlite_scenarios.UndecodableScenario,
            sqlite_recipe_images.UndecodableRecipeImage,
        ) as error:
            raise ReadFailed(self._message(message, error)) from error

    def on_connection[*A, T](
        self, function: Callable[[sqlite3.Connection, *A], T]
    ) -> Callable[[*A], T]:
        """``function`` bound to the store's connection, to be run on the store's thread."""
        return lambda *args: function(self._db, *args)

    def describe_unreadable(self, error: sqlite3.Error) -> Unreadable:
        return Unreadable(self._message("it can't be read from", error))

    def find_locks(self, workspace: str) -> SessionLocks:
        if workspace not in self._locks_by_workspace:
            locks = SessionLocks(self.find_lock_dir(workspace))
            if self._closed:
                locks.close()
            self._locks_by_workspace[workspace] = locks
        return self._locks_by_workspace[workspace]

    def find_lock_dir(self, workspace: str) -> Path:
        return self._state_dir / LOCKS / workspace

    def mark_seq(self, seq: int) -> None:
        """Raise the highest ``seq`` to ``seq`` if it's higher; call it on the store's thread."""
        self._high_water_seq = max(self._high_water_seq, seq)

    def read_log_size(self, workspace: str) -> None:
        """Read the size of the workspace ``workspace``'s logs afresh, logging a failure and
        keeping the size it had; call it on the store's thread."""
        try:
            self._log_sizes_by_workspace[workspace] = sqlite_log.log_size(self._db, workspace)
        except sqlite3.Error as error:
            message = "Couldn't read the size of the workspace %s's logs from %s: %s"
            logger.warning(message, workspace, self._database, error)

    def find_log_size(self, workspace: str) -> int:
        return self._log_sizes_by_workspace.get(workspace, 0)

    def _message(self, message: str, error: Exception) -> str:
        return f"{message} {self._database}: {error}"

    def _failed(self, message: str, error: sqlite3.Error) -> StorageFailed:
        return StorageFailed(message, str(self._database), str(error), error_kind(error))

    async def _call[*A, T](self, function: Callable[[*A], T], *args: *A) -> T:
        if self._closed:
            raise sqlite3.ProgrammingError("the store is closed")
        return await asyncio.wrap_future(self._executor.submit(function, *args))

    @property
    def _db(self) -> sqlite3.Connection:
        assert self._connection is not None, "The store isn't open."
        return self._connection

    def _connect(self) -> None:
        self._connection = open_database(self._database)
        self._high_water_seq = sqlite_log.max_seq(self._connection)
        self._log_sizes_by_workspace = sqlite_log.log_sizes(self._connection)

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
            raise StoreError(self._backup_failed(target, word_error(error))) from error

    def _backup_failed(self, target: Path, reason: str) -> str:
        return f"Couldn't back up the database {self._database} to {target}: {reason}"

    def _disconnect(self) -> None:
        if self._connection is not None:
            self._connection.close()

    def _reserve(self, seq: int) -> None:
        sqlite_log.reserve(self._db, seq)
        self.mark_seq(seq)

    def _latest_seq(self) -> int:
        self.mark_seq(sqlite_log.max_seq(self._db))
        return self._high_water_seq


class WorkspaceStore:
    """The workspace ``workspace_id``'s part of ``store``: every call is scoped to it but for the
    highest ``seq``, which is the store's across workspaces; closing ``store`` closes it."""

    def __init__(self, store: SqliteStore, workspace_id: str) -> None:
        self._store = store
        self._id = workspace_id

    @property
    def workspace_id(self) -> str:
        return self._id

    @property
    def ledger(self) -> SqliteStore:
        return self._store

    @property
    def background_findings(self) -> SqliteStore:
        return self._store

    async def record_turn_memory(self, memory: TurnMemory, kept: int) -> None:
        await self._store.record_turn_memory(memory, kept)

    async def list_turn_memory(self, workspace_ids: Collection[str]) -> list[TurnMemory]:
        return await self._store.list_turn_memory(workspace_ids)

    async def save(self, record: SessionRecord, changed: TaskRows | None = None) -> None:
        message = f"Couldn't save the session {record.id} to"
        function = self._bind(sqlite_sessions.save)
        await self._run_on_session(record.id, message, function, record, changed, write=True)

    async def load(self, session_id: str) -> SessionRecord | Unreadable:
        check_session_id(session_id)
        function = self._bind(sqlite_sessions.load)
        return await self._store.read_or(self._store.describe_unreadable, function, session_id)

    async def list_sessions(self, only: str | None = None) -> list[StoredSession]:
        function = self._bind(sqlite_sessions.list_sessions)
        rows = await self._store.run_or_raise("Couldn't list the sessions in", function, only)
        locks = self._store.find_locks(self._id)
        return await asyncio.to_thread(self._listed, locks, rows)

    async def list_task_states(
        self, excluding: str, active_after: datetime | None
    ) -> list[SavedTasks]:
        function = self._bind(sqlite_sessions.list_task_texts)
        texts = await self._store.run_or_raise(
            "Couldn't list the tasks in", function, excluding, active_after
        )
        return await asyncio.to_thread(_parse_saved_tasks, texts)

    async def list_landings(self, excluding: str, prefix: str) -> list[Landing]:
        function = self._bind(sqlite_sessions.list_landed_texts)
        texts = await self._store.run_or_raise(
            "Couldn't list the landed tasks in", function, excluding, prefix
        )
        return [
            Landing(commit, ended_at)
            for commit, text in texts
            if (ended_at := _parse_aware_time(text)) is not None
        ]

    async def delete(self, session_id: str) -> None:
        message = f"Couldn't delete the session {session_id} from"
        await self._run_on_session(session_id, message, self._delete, session_id, write=True)
        locks = self._store.find_locks(self._id)
        try:
            await locks.remove(session_id)
        except StoreFailed as error:
            lock = locks.path(session_id)
            detail = error.__cause__ or error
            message = f"Deleted the session {session_id}, but couldn't remove its lock file {lock}"
            raise LockLeft(f"{message}: {detail}") from error

    def max_seq(self) -> int:
        return self._store.max_seq()

    async def latest_seq(self) -> int:
        return await self._store.latest_seq()

    def log_size(self) -> int:
        return self._store.find_log_size(self._id)

    async def reserve(self, seq: int) -> None:
        await self._store.reserve(seq)

    async def append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        message = f"Couldn't save the events of the session {session_id} to"
        return await self._run_on_session(
            session_id, message, self._append, session_id, envelopes, write=True
        )

    async def read_recent_events(self, session_id: str, limit: PageLimit) -> list[SizedEvent]:
        message = f"Couldn't read the events of the session {session_id} from"
        function = self._bind(sqlite_log.read_recent_events)
        return await self._run_on_session(session_id, message, function, session_id, limit)

    async def read_events_before(
        self, session_id: str, before_seq: int, limit: PageLimit, role: PagedRole | None = None
    ) -> LogPage[SizedEvent]:
        message = f"Couldn't read the events of the session {session_id} from"
        page = sqlite_log.PageAsked(before_seq, limit, role)
        function = self._bind(sqlite_log.read_events_before)
        return await self._run_on_session(session_id, message, function, session_id, page)

    async def read_role(self, session_id: str, role: str) -> PagedRole:
        message = f"Couldn't read the {role} of the session {session_id} from"
        function = self._bind(sqlite_log.read_role)
        return await self._run_on_session(session_id, message, function, session_id, role)

    async def read_events_after(self, session_id: str, after_seq: int) -> list[EventEnvelope]:
        message = f"Couldn't read the events of the session {session_id} from"
        function = self._bind(sqlite_log.read_events_after)
        return await self._run_on_session(session_id, message, function, session_id, after_seq)

    async def read_log_bounds(self, session_id: str, since: int) -> LogBounds:
        message = f"Couldn't read where the session {session_id}'s log stands in"
        function = self._bind(sqlite_log.read_log_bounds)
        return await self._run_on_session(session_id, message, function, session_id, since)

    async def trim(self, session_id: str, limit: int, target: int) -> None:
        message = f"Couldn't trim the events of the session {session_id} in"
        await self._run_on_session(
            session_id, message, self._trim, session_id, limit, target, write=True
        )

    async def is_trimmed(self, session_id: str) -> bool:
        message = f"Couldn't read whether the session {session_id}'s log was trimmed in"
        function = self._bind(sqlite_log.is_trimmed)
        return await self._run_on_session(session_id, message, function, session_id)

    async def forget(self, session_id: str) -> None:
        message = f"Couldn't delete the events of the session {session_id} from"
        await self._run_on_session(session_id, message, self._forget, session_id, write=True)

    async def acquire(self, session_id: str) -> bool:
        return await self._store.find_locks(self._id).acquire(session_id)

    async def release(self, session_id: str) -> None:
        await self._store.find_locks(self._id).release(session_id)

    async def load_review_count(self) -> SuperReviewCount:
        message = "Couldn't read the review count from"
        return await self._run(message, self._bind(sqlite_reviews.read_review_count))

    async def save_review_count(self, count: SuperReviewCount) -> None:
        message = "Couldn't save the review count to"
        function = self._bind(sqlite_reviews.save_review_count)
        await self._run(message, function, count, write=True)

    async def load_fired_times(self) -> dict[str, datetime]:
        message = "Couldn't read the schedules' last-fired times from"
        return await self._run(message, self._bind(sqlite_reviews.read_fired_times))

    async def save_fired_times(self, fired: Mapping[str, datetime]) -> None:
        message = "Couldn't save the schedules' last-fired times to"
        function = self._bind(sqlite_reviews.save_fired_times)
        await self._run(message, function, fired, write=True)

    async def load_merge_holds(self) -> tuple[AnyHold, ...]:
        message = "Couldn't read the merge holds from"
        return await self._run(message, self._bind(sqlite_reviews.read_merge_holds))

    async def save_merge_holds(self, holds: Sequence[AnyHold]) -> None:
        message = "Couldn't save the merge holds to"
        function = self._bind(sqlite_reviews.save_merge_holds)
        await self._run(message, function, holds, write=True)

    async def load_record_moves(self) -> dict[str, str]:
        message = "Couldn't read the record moves from"
        return await self._run(message, self._bind(sqlite_reviews.read_record_moves))

    async def save_record_moves(self, moves: Mapping[str, str]) -> None:
        message = "Couldn't save the record moves to"
        function = self._bind(sqlite_reviews.save_record_moves)
        await self._run(message, function, moves, write=True)

    async def save_report(self, report: NewReport) -> int:
        message = "Couldn't save a report to"
        return await self._run(message, self._bind(sqlite_reports.save), report, write=True)

    async def list_reports(self) -> list[ReportSummary]:
        return await self._run(
            "Couldn't list the reports in", self._bind(sqlite_reports.list_reports)
        )

    async def load_report(self, report_id: int) -> ReportShown | None:
        message = f"Couldn't read the report {report_id} from"
        return await self._run(message, self._bind(sqlite_reports.load_report), report_id)

    async def delete_report(self, report_id: int) -> bool:
        message = f"Couldn't delete the report {report_id} from"
        function = self._bind(sqlite_reports.delete)
        return await self._run(message, function, report_id, write=True)

    async def load_habitat(self) -> HabitatRecord | None:
        return await self._run("Couldn't read the habitat from", self._bind(sqlite_habitats.load))

    async def save_habitat(self, record: HabitatRecord) -> None:
        if record.workspace_id != self._id:
            raise StoreFailed(
                f"Won't save the habitat of the workspace {record.workspace_id} as the"
                f" workspace {self._id}'s"
            )
        message = "Couldn't save the habitat to"
        function = self._store.on_connection(sqlite_habitats.save)
        await self._run(message, function, record, write=True)

    async def save_habitat_proof(self, proof: HabitatProof) -> int:
        message = "Couldn't save a habitat proof to"
        function = self._bind(sqlite_habitats.save_proof)
        return await self._run(message, function, proof, write=True)

    async def save_recipe_image(self, image: RecipeImage) -> None:
        message = "Couldn't save a recipe's habitat to"
        function = self._bind(sqlite_recipe_images.save)
        await self._run(message, function, image, write=True)

    async def list_recipe_images(self) -> list[RecipeImage]:
        message = "Couldn't read the recipes' habitats from"
        return await self._run(message, self._bind(sqlite_recipe_images.list_images))

    async def delete_recipe_images(self, names: Collection[str]) -> None:
        message = "Couldn't delete recipes' habitats from"
        function = self._bind(sqlite_recipe_images.delete)
        await self._run(message, function, tuple(names), write=True)

    async def save_proof(self, proof: Proof) -> int:
        message = "Couldn't save a finding proof to"
        function = self._bind(sqlite_proofs.save)
        return await self._run(message, function, proof, write=True)

    async def load_proof(self, proof_id: int) -> StoredProof | None:
        message = f"Couldn't read the finding proof {proof_id} from"
        return await self._run(message, self._bind(sqlite_proofs.load_proof), proof_id)

    async def list_kept_proof_paths(self, session_id: str) -> list[str]:
        message = f"Couldn't list the files of the session {session_id}'s proofs in"
        return await self._run(message, self._bind(sqlite_proofs.list_kept_paths), session_id)

    async def list_path_proofs(self, session_id: str, path: str) -> list[StoredProof]:
        message = f"Couldn't list the finding proofs of the session {session_id} holding {path} in"
        function = self._bind(sqlite_proofs.list_path_proofs)
        return await self._run(message, function, session_id, path)

    async def list_offered_commands(self, session_id: str) -> list[OfferedCommand]:
        message = f"Couldn't list the folder commands of the session {session_id}'s proofs in"
        function = self._bind(sqlite_proofs.list_offered_commands)
        return await self._run(message, function, session_id)

    async def list_newest_proofs(
        self, session_id: str, findings: Collection[FindingKey]
    ) -> list[StoredProof]:
        message = f"Couldn't list the finding proofs of the session {session_id}'s findings in"
        function = self._bind(sqlite_proofs.list_newest_proofs)
        return await self._run(message, function, session_id, findings)

    async def set_proof_state(self, proof_id: int, state: ProofRecordState) -> bool:
        message = f"Couldn't set the state of the finding proof {proof_id} in"
        function = self._bind(sqlite_proofs.set_state)
        return await self._run(message, function, proof_id, state, write=True)

    async def set_proof_hidden(self, proof_id: int, hidden: Mapping[str, str]) -> bool:
        message = f"Couldn't set the hidden variant of the finding proof {proof_id} in"
        function = self._bind(sqlite_proofs.set_hidden)
        return await self._run(message, function, proof_id, hidden, write=True)

    async def give_proofs_task(self, filing: ProofFiling) -> int:
        message = f"Couldn't give the finding proofs of batch {filing.batch} their task in"
        function = self._bind(sqlite_proofs.give_task)
        return await self._run(message, function, filing, write=True)

    async def list_task_proofs(
        self, session_id: str, task_ids: Collection[str]
    ) -> list[StoredProof]:
        message = f"Couldn't list the finding proofs of the session {session_id}'s tasks in"
        function = self._bind(sqlite_proofs.list_task_proofs)
        return await self._run(message, function, session_id, task_ids)

    async def save_finding_details(self, details: Sequence[FindingDetail]) -> None:
        message = "Couldn't save the findings' details to"
        function = self._bind(sqlite_finding_details.save)
        await self._run(message, function, tuple(details), write=True)

    async def load_finding(self, session_id: str, task_id: str, finding: str) -> KeptFinding | None:
        message = "Couldn't read a finding's details from"
        function = self._bind(sqlite_finding_details.load)
        return await self._run(message, function, session_id, task_id, finding)

    async def add_scenario(self, scenario: Scenario, steps: Sequence[ScenarioStep] = ()) -> int:
        message = "Couldn't add a scenario to"
        function = self._bind(sqlite_scenarios.add)
        return await self._run(message, function, scenario, steps, write=True)

    async def update_scenario(self, stored: StoredScenario) -> bool:
        message = f"Couldn't update the scenario {name_scenario(stored.id)} in"
        function = self._bind(sqlite_scenarios.update)
        return await self._run(message, function, stored, write=True)

    async def update_scenarios(self, changed: Collection[StoredScenario]) -> frozenset[int]:
        message = "Couldn't update the scenarios in"
        function = self._bind(sqlite_scenarios.update_many)
        return await self._run(message, function, changed, write=True)

    async def save_scenario_files(self, stored: StoredScenario, written: ScenarioFiles) -> bool:
        message = f"Couldn't save the files of the scenario {name_scenario(stored.id)} in"
        function = self._bind(sqlite_scenarios.save_files)
        return await self._run(message, function, stored, written, write=True)

    async def add_scenario_steps(self, scenario_id: int, steps: Sequence[ScenarioStep]) -> bool:
        message = f"Couldn't add to the history of the scenario {name_scenario(scenario_id)} in"
        function = self._bind(sqlite_scenarios.add_steps)
        return await self._run(message, function, scenario_id, steps, write=True)

    async def list_scenario_steps(
        self, session_id: str, scenario_id: int
    ) -> tuple[ScenarioStep, ...]:
        message = f"Couldn't read the history of the scenario {name_scenario(scenario_id)} from"
        function = self._bind(sqlite_scenarios.list_steps)
        return await self._run(message, function, session_id, scenario_id)

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        message = "Couldn't save the scenarios' last outputs in"
        function = self._bind(sqlite_scenarios.save_outputs)
        return await self._run(message, function, outputs, write=True)

    async def load_scenario(self, scenario_id: int) -> LoadedScenario | None:
        message = f"Couldn't read the scenario {name_scenario(scenario_id)} from"
        return await self._run(message, self._bind(sqlite_scenarios.load), scenario_id)

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        message = "Couldn't read the scenarios' commands from"
        function = self._bind(sqlite_scenarios.read_commands)
        return await self._run(message, function, scenario_ids)

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        message = f"Couldn't list the session {session_id}'s scenarios in"
        function = self._bind(sqlite_scenarios.list_session)
        return await self._run(message, function, session_id)

    def _bind[*A, T](
        self, function: Callable[[sqlite3.Connection, str, *A], T]
    ) -> Callable[[*A], T]:
        bound = self._store.on_connection(function)
        return lambda *args: bound(self._id, *args)

    async def _run[*A, T](
        self, message: str, function: Callable[[*A], T], *args: *A, write: bool = False
    ) -> T:
        return await self._store.run_or_raise(message, function, *args, write=write)

    async def _run_on_session[*A, T](
        self,
        session_id: str,
        message: str,
        function: Callable[[*A], T],
        *args: *A,
        write: bool = False,
    ) -> T:
        check_session_id(session_id)
        return await self._run(message, function, *args, write=write)

    def _append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        added, highest = self._bind(sqlite_log.append)(session_id, envelopes)
        self._store.mark_seq(highest)
        self._store.read_log_size(self._id)
        return added

    def _trim(self, session_id: str, limit: int, target: int) -> None:
        self._bind(sqlite_log.trim)(session_id, limit, target)
        self._store.read_log_size(self._id)

    def _forget(self, session_id: str) -> None:
        self._bind(sqlite_log.forget)(session_id)
        self._store.read_log_size(self._id)

    def _delete(self, session_id: str) -> None:
        self._bind(sqlite_sessions.delete)(session_id)
        self._store.read_log_size(self._id)

    def _listed(self, locks: SessionLocks, rows: list[SavedText]) -> list[StoredSession]:
        try:
            self._store.find_lock_dir(self._id).mkdir(parents=True, exist_ok=True)
            with locks.checking():
                return [
                    StoredSession(
                        row.id, parse_record(row.record, row.tasks), locks.held_elsewhere(row.id)
                    )
                    for row in rows
                ]
        except OSError as error:
            message = f"Couldn't list the sessions in {self._store.database}: their locks can't be"
            raise ReadFailed(f"{message} checked: {word_os_error(error)}") from error


def _parse_aware_time(text: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return None if parsed.tzinfo is None else parsed


def _parse_saved_tasks(texts: Mapping[str, Sequence[str]]) -> list[SavedTasks]:
    return [SavedTasks(session_id, parse_tasks(tasks)) for session_id, tasks in texts.items()]
