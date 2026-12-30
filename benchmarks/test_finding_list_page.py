import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.finding_list import build_finding_list_tools
from orbit.agent.application.keeper import SessionKeeper
from orbit.agent.application.storage_halt import HaltHooks, StorageHalt
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.execution import ignore_awaited
from orbit.protocol import (
    PLANNER_ORIGIN,
    REVIEW_ORIGIN,
    EventEnvelope,
    FindingState,
    TaskSpec,
    TaskState,
)

SAVED_SESSIONS = 300
REVIEWED_COMMITS_PER_SESSION = 10
SESSIONS_IN_WINDOW = 5
START = datetime(2026, 1, 1, tzinfo=UTC)
SESSION_LENGTH = timedelta(hours=1)
PROMPT = "Add the parser\n\n" + "Where, change, keep and done. " * 20
OPEN = "open"


def _make_reviewed_commit(session: int, number: int) -> tuple[TaskState, ...]:
    landed_at = START + session * SESSION_LENGTH + timedelta(minutes=number)
    planned, review, filed = (f"{number * 3 + offset}" for offset in range(1, 4))
    return (
        TaskState(
            id=planned,
            task=TaskSpec(prompt=PROMPT),
            status="completed",
            origin=PLANNER_ORIGIN,
            commit=f"{session:06x}{number:04x}" + "0" * 30,
            started_at=landed_at,
            ended_at=landed_at,
        ),
        TaskState(
            id=review,
            task=TaskSpec(prompt=PROMPT, role="tests-reviewer"),
            status="completed",
            origin=REVIEW_ORIGIN,
            reviewed=(planned,),
            started_at=landed_at,
            ended_at=landed_at,
            findings=(
                FindingState(id="F1", title="No test", lens="tests", kind="weak_test", task=filed),
            ),
        ),
        TaskState(id=filed, task=TaskSpec(prompt=PROMPT), status="pending"),
    )


def _make_session(session: int) -> SessionRecord:
    tasks = tuple(
        state
        for number in range(REVIEWED_COMMITS_PER_SESSION)
        for state in _make_reviewed_commit(session, number)
    )
    last_active = START + (session + 1) * SESSION_LENGTH
    return SessionRecord(
        id=f"s{session:04}", name="saved", created=START, last_active=last_active, tasks=tasks
    )


async def _divert_nothing() -> tuple[list[EventEnvelope], str | None]:
    return [], None


async def _open_keeper(store: SqliteStore, state: Path) -> SessionKeeper:
    registered = await WorkspaceRegistry(store).find_or_register(str(state / "repo"))
    view = store.workspace_view(registered.workspace_id)
    for session in range(SAVED_SESSIONS):
        await view.save(_make_session(session))
    halt = StorageHalt(ignore_awaited, HaltHooks(_divert_nothing, ignore_awaited, ignore_awaited))
    return SessionKeeper(view, ignore_awaited, halt)


@pytest.fixture
def loop() -> Iterator[asyncio.AbstractEventLoop]:
    running = asyncio.new_event_loop()
    yield running
    running.close()


@pytest.fixture
def store(loop: asyncio.AbstractEventLoop, tmp_path: Path) -> Iterator[SqliteStore]:
    opened = loop.run_until_complete(SqliteStore.open(tmp_path))
    yield opened
    loop.run_until_complete(opened.close())


def test_a_findings_page_since_a_recent_landing_over_many_saved_sessions(
    benchmark: BenchmarkFixture,
    loop: asyncio.AbstractEventLoop,
    store: SqliteStore,
    tmp_path: Path,
) -> None:
    keeper = loop.run_until_complete(_open_keeper(store, tmp_path))
    board = TaskBoard()
    board.restore(_make_reviewed_commit(SAVED_SESSIONS, 0))
    since = _make_reviewed_commit(SAVED_SESSIONS - SESSIONS_IN_WINDOW, 0)[0].commit
    assert since is not None
    list_findings = build_finding_list_tools(board, keeper, None)["list_findings"]

    def read_page() -> str:
        reply = loop.run_until_complete(list_findings({"since": since[:12]}))
        assert not reply.is_error, reply.text
        return reply.text

    text = benchmark(read_page)
    assert text.startswith(
        f"Planned commits: {SESSIONS_IN_WINDOW * REVIEWED_COMMITS_PER_SESSION}\n"
    )
