import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import BackgroundSettings, Catalog, Event, TaskSpec, TaskState
from tests.agent_fakes import ROOMY_HABITAT, Ticks, host_for
from tests.connection_helpers import joined, until

WORKSPACES = 3
SESSIONS = 50
TASKS = 200
SAVED = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _record(number: int) -> SessionRecord:
    tasks = tuple(
        TaskState(id=str(task), task=TaskSpec(prompt="Add the parser."), status="completed")
        for task in range(1, TASKS + 1)
    )
    saved = SAVED + timedelta(hours=number)
    return SessionRecord(
        id=f"s{number}",
        name=f"Session {number}",
        created=saved,
        last_active=saved,
        last_task=TASKS,
        tasks=tasks,
    )


async def _store_host(store: SqliteStore, path: Path) -> WorkspaceHost:
    path.mkdir()
    registered = await WorkspaceRegistry(store).find_or_register(str(path))
    view = store.workspace_view(registered.workspace_id)
    for number in range(SESSIONS):
        await view.save(_record(number))
    return host_for(store=view, workspace_id=view.workspace_id, clock=Ticks(), new_id=lambda: "new")


def _check_cap(limit: int) -> Callable[[Event], bool]:
    return lambda event: (
        isinstance(event, Catalog)
        and event.background == BackgroundSettings(enabled=True, max_at_once=limit)
    )


async def _change_background(
    plane: ControlPlane, connection: SessionConnection, limit: int
) -> None:
    plane.cap_background_tests(limit)
    await until(connection, _check_cap(limit))


def test_a_background_change_with_many_saved_sessions_in_each_workspace(
    benchmark: BenchmarkFixture, tmp_path: Path
) -> None:
    loop = asyncio.new_event_loop()
    store = loop.run_until_complete(SqliteStore.open(tmp_path / "state"))
    hosts = [
        loop.run_until_complete(_store_host(store, tmp_path / f"w{number}"))
        for number in range(WORKSPACES)
    ]
    plane = ControlPlane(hosts, parts=PlaneParts(habitat=ROOMY_HABITAT))
    limits = iter(range(1, 1_000_000))

    async def start() -> SessionConnection:
        await plane.start()
        connection = await joined(plane, host=hosts[0], read=True)
        await _change_background(plane, connection, next(limits))
        return connection

    try:
        connection = loop.run_until_complete(start())
        benchmark(
            lambda: loop.run_until_complete(_change_background(plane, connection, next(limits)))
        )
    finally:
        loop.run_until_complete(plane.close())
        loop.run_until_complete(store.close())
        loop.close()
