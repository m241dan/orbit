from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orbit.agent.application.ports import TurnMemoryStore
from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.turn_memory import TURN_MEMORY_KEPT, TurnMemory
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from tests.agent_fakes import FakeStore
from tests.store_views import open_view

STARTED = datetime(2026, 12, 30, 9, 15, 30, 125000, tzinfo=UTC)

TURN = TurnMemory(
    workspace_id="w1",
    role="coder",
    started_at=STARTED,
    duration=timedelta(minutes=3, seconds=30),
    held=convert_megabytes(3000),
    peaks=MemoryPeaks(convert_megabytes(1200), convert_megabytes(40), 3),
    killed="not_killed",
)

KEPT = 3

type MakeStore = Callable[[Path], Awaitable[TurnMemoryStore]]


async def make_fake(state: Path) -> TurnMemoryStore:
    return FakeStore()


@pytest.fixture
async def opened() -> AsyncIterator[list[SqliteStore]]:
    stores: list[SqliteStore] = []
    yield stores
    for store in stores:
        await store.close()


@pytest.fixture(params=["fake", "sqlite"])
def make_store(request: pytest.FixtureRequest, opened: list[SqliteStore]) -> MakeStore:
    async def make_sqlite(state: Path) -> TurnMemoryStore:
        opened.append(await SqliteStore.open(state))
        return opened[-1]

    return make_fake if request.param == "fake" else make_sqlite


def turn_numbered(number: int, workspace_id: str = "w1") -> TurnMemory:
    return replace(TURN, workspace_id=workspace_id, started_at=STARTED + timedelta(hours=number))


async def test_a_turn_recorded_is_listed_whole(make_store: MakeStore, state: Path) -> None:
    store = await make_store(state)
    unlimited = replace(TURN, role="reviewer", held=None, killed="killed")
    await store.record_turn_memory(TURN, TURN_MEMORY_KEPT)
    await store.record_turn_memory(unlimited, TURN_MEMORY_KEPT)
    assert await store.list_turn_memory(["w1"]) == [TURN, unlimited]


async def test_only_the_workspaces_asked_for_are_listed(make_store: MakeStore, state: Path) -> None:
    store = await make_store(state)
    for workspace_id in ("w1", "w2", "w3"):
        await store.record_turn_memory(replace(TURN, workspace_id=workspace_id), TURN_MEMORY_KEPT)
    listed = await store.list_turn_memory(["w3", "w1"])
    assert [turn.workspace_id for turn in listed] == ["w1", "w3"]
    assert await store.list_turn_memory([]) == []


async def test_a_workspace_keeps_only_its_newest_turns_leaving_another_alone(
    make_store: MakeStore, state: Path
) -> None:
    store = await make_store(state)
    await store.record_turn_memory(turn_numbered(0, "w2"), KEPT)
    for number in range(KEPT + 1):
        await store.record_turn_memory(turn_numbered(number), KEPT)
    kept = await store.list_turn_memory(["w1"])
    assert kept == [turn_numbered(number) for number in range(1, KEPT + 1)]
    assert await store.list_turn_memory(["w2"]) == [turn_numbered(0, "w2")]


async def test_a_turn_recorded_through_a_workspace_view_is_listed_by_the_database(
    state: Path, tmp_path: Path
) -> None:
    view = await open_view(state, tmp_path)
    try:
        turn = replace(TURN, workspace_id=view.workspace_id)
        await view.record_turn_memory(turn, TURN_MEMORY_KEPT)
        assert await view.store.list_turn_memory([view.workspace_id]) == [turn]
        assert await view.list_turn_memory([view.workspace_id]) == [turn]
    finally:
        await view.close()


async def test_purging_a_workspace_deletes_its_turns_and_no_others(
    state: Path, tmp_path: Path
) -> None:
    store = await SqliteStore.open(state)
    try:
        registry = WorkspaceRegistry(store)
        purged, kept = [
            (await registry.find_or_register(str(tmp_path / name))).workspace_id
            for name in ("purged", "kept")
        ]
        await store.record_turn_memory(replace(TURN, workspace_id=purged), TURN_MEMORY_KEPT)
        await store.record_turn_memory(replace(TURN, workspace_id=kept), TURN_MEMORY_KEPT)
        await registry.purge(purged)
        assert await store.list_turn_memory([purged]) == []
        assert await store.list_turn_memory([kept]) == [replace(TURN, workspace_id=kept)]
    finally:
        await store.close()


def test_orbit_keeps_each_workspaces_newest_thousand_turns() -> None:
    assert TURN_MEMORY_KEPT == 1000
