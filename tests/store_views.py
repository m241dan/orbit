import sqlite3
import threading
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.domain.sessions import SessionRecord, record_json
from orbit.agent.external.sqlite_schema import open_database
from orbit.agent.external.sqlite_store import THREAD_PREFIX, SqliteStore, WorkspaceStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import EventEnvelope, Notice, encode
from tests.agent_fakes import by_count, notice, strip_sizes


class OwnView(WorkspaceStore):
    """The view of the workspace ``workspace_id`` in ``store``, which is its own: closing the
    view closes the store."""

    def __init__(self, store: SqliteStore, workspace_id: str) -> None:
        super().__init__(store, workspace_id)
        self.store = store

    async def close(self) -> None:
        await self.store.close()


async def open_view(state: Path, workspace: Path | str) -> OwnView:
    store = await SqliteStore.open(state)
    try:
        workspace_id = (
            await WorkspaceRegistry(store).find_or_register(str(workspace))
        ).workspace_id
    except BaseException:
        await store.close()
        raise
    return OwnView(store, workspace_id)


async def workspace_id_of(state: Path, workspace: Path | str) -> str:
    view = await open_view(state, workspace)
    await view.close()
    return view.workspace_id


async def logged(state: Path, workspace: Path | str) -> list[EventEnvelope]:
    store = await open_view(state, workspace)
    try:
        return strip_sizes(await store.read_recent_events("s1", by_count(100)))
    finally:
        await store.close()


def parked_notice(seq: int) -> EventEnvelope:
    return EventEnvelope(seq=seq, session="s1", payload=Notice(message=f"parked {seq}"))


def park(path: Path, *seqs: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{encode(parked_notice(seq))}\n" for seq in seqs))
    return path


async def park_in_state(state: Path, workspace: Path | str, *seqs: int) -> Path:
    workspace_id = await workspace_id_of(state, workspace)
    return park(state / "fallback" / f"{workspace_id}-s1.jsonl", *seqs)


type Opener = Callable[[Path], Awaitable[OwnView]]


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    path = tmp_path / "project"
    path.mkdir()
    return path


@pytest.fixture
async def store(state: Path) -> AsyncIterator[SqliteStore]:
    """A store in ``state``, closed after the test."""
    opened = await SqliteStore.open(state)
    yield opened
    await opened.close()


@pytest.fixture
async def open_store(state: Path) -> AsyncIterator[Opener]:
    """Opens a store in ``state`` for a workspace, closing it after the test."""
    opened: list[OwnView] = []

    async def open_at(workspace: Path) -> OwnView:
        opened.append(await open_view(state, workspace))
        return opened[-1]

    yield open_at
    for store in opened:
        await store.close()


def big(seq: int, session: str = "abc") -> EventEnvelope:
    return notice(seq, session, "x" * 10_000)


WHEN = datetime(2026, 10, 17, 14, 30, tzinfo=UTC)


def record(session_id: str = "abc", name: str = "Oct 17 14:30") -> SessionRecord:
    return SessionRecord(id=session_id, name=name, created=WHEN, last_active=WHEN)


SAVED = record(name="auth rework")


def old_sessions(orbit_dir: Path) -> Path:
    sessions = orbit_dir / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "abc.json").write_text(record_json(SAVED))
    return sessions


@contextmanager
def database(state: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(state / "orbit.db", isolation_level=None)) as connection:
        yield connection


def store_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name.startswith(THREAD_PREFIX)]


async def fill_up(store: OwnView) -> None:
    def cap() -> None:
        (pages,) = store.store._db.execute("PRAGMA page_count").fetchone()
        store.store._db.execute(f"PRAGMA max_page_count = {pages}")

    await store.store._call(cap)


async def statement_started(store: OwnView) -> threading.Event:
    """An event set once ``store``'s database starts running a statement from now on, as a call
    on its thread does before waiting for a lock another connection holds."""
    started = threading.Event()

    def trace() -> None:
        store.store._db.set_trace_callback(lambda statement: started.set())

    await store.store._call(trace)
    return started


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(open_database(tmp_path / "orbit.db")) as opened:
        opened.execute(
            "INSERT INTO workspaces (id, path, name) VALUES (?, ?, ?)",
            ("w1", str(tmp_path), "project"),
        )
        yield opened
