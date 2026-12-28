from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, SessionStore, StorageFailed
from orbit.agent.domain.scenarios import (
    Scenario,
    StoredScenario,
)
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import PLANNER_SCENARIO_AUTHOR, WRITER_SCENARIO_AUTHOR
from tests.agent_fakes import FakeStore
from tests.store_views import Opener, database

MARKER = "hidden-text-7f3a91"

SCENARIO = Scenario(
    session_id="s1",
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("3", "4"),
    author=PLANNER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 27, 9, 26, 53, 589793, tzinfo=UTC),
)

WRITTEN = replace(
    SCENARIO,
    title="A refused login says why",
    author=WRITER_SCENARIO_AUTHOR,
    files={".orbit-hidden/test_login.py": f"assert '{MARKER}'\n"},
    command=("pytest", ".orbit-hidden/test_login.py"),
)


@dataclass(frozen=True)
class Stores:
    """The store of workspace A and the store of workspace B, kept in the same place."""

    store: SessionStore
    other: SessionStore


async def sqlite_stores(open_store: Opener, workspace: Path, tmp_path: Path) -> Stores:
    store = await open_store(workspace)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other_id = (await WorkspaceRegistry(store.store).find_or_register(str(other_dir))).workspace_id
    return Stores(store, store.store.workspace_view(other_id))


@pytest.fixture(params=["fake", "sqlite"])
async def stores(
    request: pytest.FixtureRequest, open_store: Opener, workspace: Path, tmp_path: Path
) -> Stores:
    if request.param == "fake":
        return Stores(FakeStore(), FakeStore(workspace_id="w2"))
    return await sqlite_stores(open_store, workspace, tmp_path)


async def test_two_scenarios_added_get_ids_1_and_2_and_load_as_added(stores: Stores) -> None:
    first = await stores.store.add_scenario(SCENARIO)
    second = await stores.store.add_scenario(WRITTEN)

    assert (first, second) == (1, 2)
    assert await stores.store.load_scenario(1) == StoredScenario(1, SCENARIO)
    assert await stores.store.load_scenario(2) == StoredScenario(2, WRITTEN)


async def test_a_scenario_loads_with_the_time_it_was_added_with(stores: Stores) -> None:
    at = datetime(2025, 11, 2, 7, 30, 5, 120, tzinfo=timezone(timedelta(hours=2)))
    scenario_id = await stores.store.add_scenario(replace(SCENARIO, at=at))

    loaded = await stores.store.load_scenario(scenario_id)

    assert loaded is not None
    assert loaded.scenario.at == at


async def test_a_scenario_never_added_loads_as_none(stores: Stores) -> None:
    assert await stores.store.load_scenario(1) is None


async def test_a_sessions_scenarios_are_listed_alone_oldest_first(stores: Stores) -> None:
    store = stores.store
    await store.add_scenario(SCENARIO)
    await store.add_scenario(replace(SCENARIO, session_id="s2"))
    await store.add_scenario(WRITTEN)

    assert await store.list_scenarios("s1") == (
        StoredScenario(1, SCENARIO),
        StoredScenario(3, WRITTEN),
    )
    assert await store.list_scenarios("s3") == ()


async def test_an_updated_scenario_loads_and_lists_with_its_new_state_and_attempts(
    stores: Stores,
) -> None:
    scenario_id = await stores.store.add_scenario(SCENARIO)
    updated = StoredScenario(
        scenario_id,
        replace(
            WRITTEN,
            approval="approved",
            status="failing",
            fix_attempts=2,
            write_attempts=3,
        ),
    )

    assert await stores.store.update_scenario(updated) is True

    assert await stores.store.load_scenario(scenario_id) == updated
    assert await stores.store.list_scenarios("s1") == (updated,)


async def test_updating_an_unknown_scenario_returns_false_and_adds_nothing(
    stores: Stores,
) -> None:
    assert await stores.store.update_scenario(StoredScenario(4, SCENARIO)) is False
    assert await stores.store.load_scenario(4) is None


async def test_updating_a_scenario_as_another_sessions_returns_false_leaving_it(
    stores: Stores,
) -> None:
    scenario_id = await stores.store.add_scenario(SCENARIO)

    moved = StoredScenario(scenario_id, replace(SCENARIO, session_id="s2", status="passing"))

    assert await stores.store.update_scenario(moved) is False
    assert await stores.store.load_scenario(scenario_id) == StoredScenario(scenario_id, SCENARIO)


async def test_another_workspaces_scenarios_are_its_own_counted_apart(stores: Stores) -> None:
    assert await stores.store.add_scenario(SCENARIO) == 1
    assert await stores.store.add_scenario(SCENARIO) == 2
    assert await stores.other.add_scenario(WRITTEN) == 1

    assert await stores.other.load_scenario(2) is None
    assert await stores.other.list_scenarios("s1") == (StoredScenario(1, WRITTEN),)
    assert await stores.other.update_scenario(StoredScenario(2, WRITTEN)) is False
    assert await stores.store.load_scenario(1) == StoredScenario(1, SCENARIO)
    assert await stores.store.add_scenario(SCENARIO) == 3


async def test_deleting_a_session_deletes_its_scenarios_and_their_ids_arent_given_again(
    stores: Stores,
) -> None:
    store = stores.store
    await store.add_scenario(replace(SCENARIO, session_id="s2"))
    await store.add_scenario(SCENARIO)
    await store.add_scenario(WRITTEN)
    await stores.other.add_scenario(SCENARIO)

    await store.delete("s1")

    assert await store.list_scenarios("s1") == ()
    assert await store.load_scenario(3) is None
    assert await store.list_scenarios("s2") == (
        StoredScenario(1, replace(SCENARIO, session_id="s2")),
    )
    assert await stores.other.list_scenarios("s1") == (StoredScenario(1, SCENARIO),)
    assert await store.add_scenario(SCENARIO) == 4


async def test_the_fakes_failing_scenario_writes_fail_as_storage() -> None:
    store = FakeStore()
    store.scenario_failure = "disk I/O error"

    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.add_scenario(SCENARIO)
    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.update_scenario(StoredScenario(1, SCENARIO))
    assert store.scenarios == {}


async def test_the_fakes_failing_scenario_reads_fail_as_reads() -> None:
    store = FakeStore()
    store.scenario_read_failure = "disk I/O error"

    with pytest.raises(ReadFailed, match="disk I/O error"):
        await store.load_scenario(1)
    with pytest.raises(ReadFailed, match="disk I/O error"):
        await store.list_scenarios("s1")


async def test_scenario_writes_once_the_store_is_closed_fail_as_storage(
    store: SqliteStore,
) -> None:
    await store.close()
    view = store.workspace_view("w1")
    with pytest.raises(StorageFailed, match="Couldn't add a scenario to"):
        await view.add_scenario(SCENARIO)
    with pytest.raises(StorageFailed, match="Couldn't update the scenario S1 in"):
        await view.update_scenario(StoredScenario(1, SCENARIO))


async def test_scenario_reads_once_the_store_is_closed_fail_as_reads(store: SqliteStore) -> None:
    await store.close()
    view = store.workspace_view("w1")
    with pytest.raises(ReadFailed, match="Couldn't read the scenario S1 from"):
        await view.load_scenario(1)
    with pytest.raises(ReadFailed, match="Couldn't list the session s1's scenarios in"):
        await view.list_scenarios("s1")


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("files", f'["{MARKER}"]'),
        ("files", f'{{"{MARKER}'),
        ("files", f'{{"a.py": ["{MARKER}"]}}'),
        ("files", 7),
        ("command", f'"{MARKER}"'),
        ("needs", f'{{"{MARKER}": 1}}'),
        ("approval", "maybe"),
        ("status", "gone"),
        ("at", "yesterday"),
        ("fix_attempts", "many"),
    ],
)
async def test_a_scenario_row_that_isnt_valid_fails_to_read_naming_it_without_its_files(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str | int
) -> None:
    store = await open_store(workspace)
    scenario_id = await store.add_scenario(WRITTEN)
    with database(state) as connection:
        connection.execute(f"UPDATE scenarios SET {column} = ?", (value,))

    with pytest.raises(ReadFailed, match="the scenario S1 isn't a valid scenario") as loaded:
        await store.load_scenario(scenario_id)
    with pytest.raises(ReadFailed, match="the scenario S1 isn't a valid scenario") as listed:
        await store.list_scenarios("s1")
    assert MARKER not in str(loaded.value)
    assert MARKER not in str(listed.value)
    assert loaded.value.__cause__ is not None
    assert MARKER not in str(loaded.value.__cause__)
    assert loaded.value.__cause__.__cause__ is None


async def test_purging_a_workspace_deletes_its_scenarios_and_counter_and_leaves_anothers(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    store = await open_store(workspace)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    registry = WorkspaceRegistry(store.store)
    other = store.store.workspace_view(
        (await registry.find_or_register(str(other_dir))).workspace_id
    )
    await store.add_scenario(SCENARIO)
    other_id = await other.add_scenario(WRITTEN)

    await registry.purge(store.workspace_id)

    assert await other.load_scenario(other_id) == StoredScenario(other_id, WRITTEN)
    with database(state) as connection:
        for table in ("scenarios", "scenario_counters"):
            assert connection.execute(
                f"SELECT count(*) FROM {table} WHERE workspace_id = ?", (store.workspace_id,)
            ).fetchone() == (0,)
