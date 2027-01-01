import sqlite3
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, SessionStore, StorageFailed
from orbit.agent.domain.scenario_runs import SCENARIO_SEED_BITS
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioVerdict,
    StoredScenario,
    UnrecordedRuns,
    count_unrecorded_run,
)
from orbit.agent.external import sqlite_scenarios
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import (
    OWNER_APPROVAL,
    PLANNER_SCENARIO_AUTHOR,
    STANDING_APPROVAL,
    WRITER_SCENARIO_AUTHOR,
)
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.store_views import Opener, database

MARKER = "hidden-text-7f3a91"
SEED = 2**SCENARIO_SEED_BITS - 1

SCENARIO = replace(
    LATE_LOGIN,
    needs=("3", "4"),
    author=PLANNER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 27, 9, 26, 53, 589793, tzinfo=UTC),
)

WRITTEN = replace(
    SCENARIO,
    title="A refused login says why",
    author=WRITER_SCENARIO_AUTHOR,
    writing="written",
    write_attempts=1,
)
FILES = ScenarioFiles(
    {".orbit-hidden/test_login.py": f"assert '{MARKER}'\n"},
    ("pytest", ".orbit-hidden/test_login.py"),
)
NO_FILES = ScenarioFiles({}, ())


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


async def add_written(store: SessionStore, scenario: Scenario = WRITTEN) -> int:
    scenario_id = await store.add_scenario(replace(scenario, writing="unwritten"))
    assert await store.save_scenario_files(StoredScenario(scenario_id, scenario), FILES)
    return scenario_id


def unwritten(scenario_id: int, scenario: Scenario = SCENARIO) -> LoadedScenario:
    return LoadedScenario(StoredScenario(scenario_id, scenario), NO_FILES)


def written(scenario_id: int, scenario: Scenario = WRITTEN) -> LoadedScenario:
    return LoadedScenario(StoredScenario(scenario_id, scenario), FILES)


@pytest.fixture(params=["fake", "sqlite"])
async def stores(
    request: pytest.FixtureRequest, open_store: Opener, workspace: Path, tmp_path: Path
) -> Stores:
    if request.param == "fake":
        return Stores(FakeStore(), FakeStore(workspace_id="w2"))
    return await sqlite_stores(open_store, workspace, tmp_path)


async def test_two_scenarios_added_get_ids_1_and_2_and_load_with_no_files(
    stores: Stores,
) -> None:
    first = await stores.store.add_scenario(SCENARIO)
    second = await stores.store.add_scenario(WRITTEN)

    assert (first, second) == (1, 2)
    assert await stores.store.load_scenario(1) == unwritten(1)
    assert await stores.store.load_scenario(2) == unwritten(2, WRITTEN)


async def test_a_scenario_loads_with_the_time_it_was_added_with(stores: Stores) -> None:
    at = datetime(2025, 11, 2, 7, 30, 5, 120, tzinfo=timezone(timedelta(hours=2)))
    scenario_id = await stores.store.add_scenario(replace(SCENARIO, at=at))

    loaded = await stores.store.load_scenario(scenario_id)

    assert loaded is not None
    assert loaded.stored.scenario.at == at


async def test_a_scenario_never_added_loads_as_none(stores: Stores) -> None:
    assert await stores.store.load_scenario(1) is None


async def test_a_sessions_scenarios_are_listed_alone_oldest_first(stores: Stores) -> None:
    store = stores.store
    await store.add_scenario(SCENARIO)
    await store.add_scenario(replace(SCENARIO, session_id="s2"))
    await add_written(store)

    assert await store.list_scenarios("s1") == (
        StoredScenario(1, SCENARIO),
        StoredScenario(3, WRITTEN),
    )
    assert await store.list_scenarios("s3") == ()


async def test_an_updated_scenario_loads_and_lists_with_its_new_state_and_attempts(
    stores: Stores,
) -> None:
    scenario_id = await add_written(stores.store)
    updated = replace(
        WRITTEN, approval="approved", status="failing", fix_attempts=2, write_attempts=3
    )

    assert await stores.store.update_scenario(StoredScenario(scenario_id, updated)) is True

    assert await stores.store.load_scenario(scenario_id) == written(scenario_id, updated)
    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, updated),)


async def test_a_status_only_update_keeps_written_and_the_saved_files_and_command(
    stores: Stores,
) -> None:
    scenario_id = await add_written(stores.store)
    passing = replace(WRITTEN, status="passing")

    assert await stores.store.update_scenario(StoredScenario(scenario_id, passing)) is True

    assert await stores.store.load_scenario(scenario_id) == written(scenario_id, passing)
    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, passing),)


QUESTION = "Does a token expire at the second it names, or after it?"


async def test_a_question_saved_with_a_scenario_loads_and_lists_with_it(stores: Stores) -> None:
    scenario_id = await add_written(stores.store)
    asked = replace(WRITTEN, approval="approved", status="disputed", question=QUESTION)

    assert await stores.store.update_scenario(StoredScenario(scenario_id, asked)) is True

    assert await stores.store.load_scenario(scenario_id) == written(scenario_id, asked)
    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, asked),)


async def test_a_status_only_update_keeps_the_question(stores: Stores) -> None:
    scenario_id = await add_written(stores.store)
    asked = replace(WRITTEN, status="disputed", question=QUESTION)
    await stores.store.update_scenario(StoredScenario(scenario_id, asked))
    counted = replace(asked, fix_attempts=1, approval="approved")

    assert await stores.store.update_scenario(StoredScenario(scenario_id, counted)) is True

    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, counted),)


async def test_a_scenario_marked_listed_in_many_lists_listed_and_keeps_it_on_later_updates(
    stores: Stores,
) -> None:
    scenario_id = await stores.store.add_scenario(SCENARIO)
    listed = replace(SCENARIO, listing="listed")

    assert await stores.store.update_scenarios((StoredScenario(scenario_id, listed),)) == {
        scenario_id
    }
    approved = replace(listed, approval="approved")
    await stores.store.update_scenario(StoredScenario(scenario_id, approved))

    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, approved),)


UNRECORDED_AT = datetime(2026, 12, 28, 10, 15, 2, 5, tzinfo=timezone(timedelta(hours=-5)))


async def test_runs_without_a_result_load_and_list_with_their_scenario_in_one_or_many_saves(
    stores: Stores,
) -> None:
    scenario_id = await add_written(stores.store)
    once = replace(WRITTEN, unrecorded=UnrecordedRuns(1, UNRECORDED_AT, "unconfirmed"))
    twice = replace(once, unrecorded=UnrecordedRuns(2, UNRECORDED_AT, "killed"))

    assert await stores.store.update_scenario(StoredScenario(scenario_id, once)) is True
    assert await stores.store.load_scenario(scenario_id) == written(scenario_id, once)
    assert await stores.store.update_scenarios([StoredScenario(scenario_id, twice)]) == {
        scenario_id
    }

    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, twice),)


async def test_a_count_cleared_by_a_result_is_saved_as_none(stores: Stores) -> None:
    scenario_id = await add_written(stores.store)
    counted = replace(WRITTEN, unrecorded=UnrecordedRuns(2, UNRECORDED_AT, "killed"))
    await stores.store.update_scenario(StoredScenario(scenario_id, counted))
    passing = replace(WRITTEN, status="passing")

    assert await stores.store.update_scenarios([StoredScenario(scenario_id, passing)]) == {
        scenario_id
    }

    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, passing),)


async def test_runs_counted_before_a_restart_are_counted_on_after_it(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    first = count_unrecorded_run(StoredScenario(scenario_id, WRITTEN), "killed", UNRECORDED_AT)
    second = count_unrecorded_run(first, "unprepared", UNRECORDED_AT + timedelta(minutes=3))
    await store.update_scenario(second)
    await store.close()

    reopened = await open_store(workspace)
    [held] = await reopened.list_scenarios("s1")
    third = count_unrecorded_run(held, "killed", UNRECORDED_AT + timedelta(minutes=9))
    await reopened.update_scenarios([third])

    assert held.scenario.unrecorded == UnrecordedRuns(2, UNRECORDED_AT, "unprepared")
    [after] = await reopened.list_scenarios("s1")
    assert after.scenario.unrecorded == UnrecordedRuns(3, UNRECORDED_AT, "killed")


async def test_a_store_from_before_runs_were_counted_opens_with_its_scenarios_counted_none(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    asked = replace(WRITTEN, status="disputed", question=QUESTION, listing="listed")
    await store.update_scenario(StoredScenario(scenario_id, asked))
    await store.close()
    drop_columns(
        state, (APPROVER_COLUMN, *VERDICT_COLUMNS, "without", "adds", *UNRECORDED_COLUMNS), 4
    )

    reopened = await open_store(workspace)

    assert await reopened.load_scenario(scenario_id) == written(scenario_id, asked)


APPROVER_COLUMN = "approved_by"
VERDICT_COLUMNS = ("verdict_kind", "verdict_words", "stopped")
UNRECORDED_COLUMNS = ("unrecorded_count", "unrecorded_since", "unrecorded_reason")


LATER_MIGRATIONS = 3


def drop_columns(state: Path, columns: tuple[str, ...], migrations: int) -> None:
    """Take the store back to before the ``migrations`` that added ``columns`` to scenarios,
    and the scenarios' histories, findings' details and recipe images' verify steps after
    them."""
    with database(state) as connection:
        connection.execute("ALTER TABLE recipe_images DROP COLUMN verify")
        connection.execute("DROP TABLE finding_details")
        connection.execute("DROP TABLE scenario_history")
        for column in columns:
            connection.execute(f"ALTER TABLE scenarios DROP COLUMN {column}")
        connection.execute(
            "DELETE FROM schema_version WHERE version > (SELECT max(version) - ? FROM"
            " schema_version)",
            (migrations + LATER_MIGRATIONS,),
        )


WITHOUT = "someone types 10,000 hours and one test runs for over a year"
ADDS = "a limit of one week"


async def test_why_a_scenario_matters_and_what_it_adds_load_and_list_with_it(
    stores: Stores,
) -> None:
    explained = replace(SCENARIO, without=WITHOUT, adds=ADDS)
    scenario_id = await stores.store.add_scenario(explained)
    only_without = await stores.store.add_scenario(replace(SCENARIO, without=WITHOUT))

    assert await stores.store.load_scenario(scenario_id) == unwritten(scenario_id, explained)
    [first, second] = await stores.store.list_scenarios("s1")
    assert (first.scenario.without, first.scenario.adds) == (WITHOUT, ADDS)
    assert (second.id, second.scenario.without, second.scenario.adds) == (
        only_without,
        WITHOUT,
        None,
    )


async def test_a_store_from_before_why_lines_were_kept_opens_with_its_scenarios_reading_none(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    await store.close()
    drop_columns(state, (APPROVER_COLUMN, *VERDICT_COLUMNS, "without", "adds"), 3)

    reopened = await open_store(workspace)
    loaded = await reopened.load_scenario(scenario_id)

    assert loaded == written(scenario_id)
    assert loaded is not None
    assert (loaded.stored.scenario.without, loaded.stored.scenario.adds) == (None, None)
    explained = replace(WRITTEN, without=WITHOUT, adds=ADDS)
    assert await reopened.update_scenario(StoredScenario(scenario_id, explained))
    assert await reopened.list_scenarios("s1") == (StoredScenario(scenario_id, explained),)


VERDICT = ScenarioVerdict("scenario", "It calls a helper outside the declared interface.")
STOPPED = "No scenario writer is enabled to repair it."


async def test_a_verdict_and_why_orbit_stopped_load_and_list_with_their_scenario(
    stores: Stores,
) -> None:
    scenario_id = await add_written(stores.store)
    judged = replace(WRITTEN, verdict=VERDICT, stopped=STOPPED)
    cleared = replace(judged, stopped=None)

    assert await stores.store.update_scenario(StoredScenario(scenario_id, judged)) is True
    assert await stores.store.load_scenario(scenario_id) == written(scenario_id, judged)
    assert await stores.store.update_scenarios([StoredScenario(scenario_id, cleared)]) == {
        scenario_id
    }

    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, cleared),)


async def test_a_verdict_cleared_is_saved_as_none(stores: Stores) -> None:
    scenario_id = await add_written(stores.store)
    await stores.store.update_scenario(
        StoredScenario(scenario_id, replace(WRITTEN, verdict=VERDICT))
    )

    assert await stores.store.update_scenario(StoredScenario(scenario_id, WRITTEN)) is True

    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, WRITTEN),)


async def test_a_store_from_before_verdicts_were_kept_opens_with_every_field_and_none_of_them(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    kept = replace(
        WRITTEN,
        approval="approved",
        status="failing",
        fix_attempts=2,
        question=QUESTION,
        without=WITHOUT,
        adds=ADDS,
        unrecorded=UnrecordedRuns(1, UNRECORDED_AT, "killed"),
    )
    await store.update_scenario(StoredScenario(scenario_id, kept))
    await store.close()
    drop_columns(state, (APPROVER_COLUMN, *VERDICT_COLUMNS), 2)

    reopened = await open_store(workspace)

    assert await reopened.load_scenario(scenario_id) == written(scenario_id, kept)
    judged = replace(kept, verdict=VERDICT, stopped=STOPPED)
    assert await reopened.update_scenario(StoredScenario(scenario_id, judged))
    assert await reopened.list_scenarios("s1") == (StoredScenario(scenario_id, judged),)


async def test_who_approved_a_scenario_loads_and_lists_with_it_and_clears_to_none(
    stores: Stores,
) -> None:
    scenario_id = await add_written(stores.store)
    approved = replace(WRITTEN, approval="approved", approved_by=STANDING_APPROVAL)

    assert await stores.store.update_scenario(StoredScenario(scenario_id, approved)) is True
    assert await stores.store.load_scenario(scenario_id) == written(scenario_id, approved)
    assert await stores.store.update_scenarios([StoredScenario(scenario_id, WRITTEN)]) == {
        scenario_id
    }

    assert await stores.store.list_scenarios("s1") == (StoredScenario(scenario_id, WRITTEN),)


async def test_a_store_from_before_approvers_were_kept_reads_its_approved_scenarios_none(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    approved = replace(WRITTEN, approval="approved", status="failing", verdict=VERDICT)
    await store.update_scenario(StoredScenario(scenario_id, approved))
    await store.close()
    drop_columns(state, (APPROVER_COLUMN,), 1)

    reopened = await open_store(workspace)

    assert await reopened.load_scenario(scenario_id) == written(scenario_id, approved)
    [listed] = await reopened.list_scenarios("s1")
    assert (listed.scenario.approval, listed.scenario.approved_by) == ("approved", None)
    owned = replace(approved, approved_by=OWNER_APPROVAL)
    assert await reopened.update_scenario(StoredScenario(scenario_id, owned))
    assert await reopened.list_scenarios("s1") == (StoredScenario(scenario_id, owned),)


@pytest.mark.parametrize(
    ("column", "field"),
    [
        ("unrecorded_count", "count"),
        ("unrecorded_since", "since"),
        ("unrecorded_reason", "reason"),
    ],
)
async def test_a_count_that_cant_be_decoded_fails_to_read_naming_the_scenario_and_field(
    open_store: Opener, state: Path, workspace: Path, column: str, field: str
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    counted = replace(WRITTEN, unrecorded=UnrecordedRuns(1, UNRECORDED_AT, "killed"))
    await store.update_scenario(StoredScenario(scenario_id, counted))
    with database(state) as connection:
        connection.execute(f"UPDATE scenarios SET {column} = ?", (MARKER,))

    with pytest.raises(ReadFailed, match=f"isn't a valid scenario: unrecorded.{field}") as read:
        await store.list_scenarios("s1")
    assert "S1" in str(read.value)
    assert MARKER not in str(read.value)


async def test_the_writing_an_update_saves_is_the_one_read_back_whatever_the_files(
    stores: Stores,
) -> None:
    scenario_id = await add_written(stores.store)
    unwritten_state = replace(WRITTEN, writing="unwritten")

    assert await stores.store.update_scenario(StoredScenario(scenario_id, unwritten_state))

    assert await stores.store.load_scenario(scenario_id) == written(scenario_id, unwritten_state)
    assert await stores.store.list_scenarios("s1") == (
        StoredScenario(scenario_id, unwritten_state),
    )


async def test_saving_files_writes_them_with_the_scenarios_state(stores: Stores) -> None:
    scenario_id = await stores.store.add_scenario(SCENARIO)

    saved = StoredScenario(scenario_id, WRITTEN)
    assert await stores.store.save_scenario_files(saved, FILES) is True

    assert await stores.store.load_scenario(scenario_id) == written(scenario_id)
    assert await stores.store.list_scenarios("s1") == (saved,)


async def test_the_writing_saving_files_saves_is_the_one_read_back_whatever_the_files(
    stores: Stores,
) -> None:
    scenario_id = await stores.store.add_scenario(WRITTEN)
    saved = StoredScenario(scenario_id, replace(WRITTEN, writing="unwritten"))

    assert await stores.store.save_scenario_files(saved, FILES) is True

    assert await stores.store.load_scenario(scenario_id) == LoadedScenario(saved, FILES)
    assert await stores.store.list_scenarios("s1") == (saved,)


async def test_saving_files_again_replaces_them(stores: Stores) -> None:
    scenario_id = await add_written(stores.store)
    again = ScenarioFiles({"test_other.py": "assert 2\n"}, ("pytest", "-x"))

    assert await stores.store.save_scenario_files(StoredScenario(scenario_id, WRITTEN), again)

    assert await stores.store.load_scenario(scenario_id) == LoadedScenario(
        StoredScenario(scenario_id, WRITTEN), again
    )


async def test_saving_files_for_an_unknown_or_another_sessions_scenario_returns_false(
    stores: Stores,
) -> None:
    scenario_id = await stores.store.add_scenario(SCENARIO)
    moved = StoredScenario(scenario_id, replace(WRITTEN, session_id="s2"))

    assert await stores.store.save_scenario_files(moved, FILES) is False
    assert await stores.store.save_scenario_files(StoredScenario(9, WRITTEN), FILES) is False
    assert await stores.store.load_scenario(scenario_id) == unwritten(scenario_id)
    assert await stores.store.load_scenario(9) is None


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
    assert await stores.store.load_scenario(scenario_id) == unwritten(scenario_id)


async def test_another_workspaces_scenarios_are_its_own_counted_apart(stores: Stores) -> None:
    assert await stores.store.add_scenario(SCENARIO) == 1
    assert await stores.store.add_scenario(SCENARIO) == 2
    assert await add_written(stores.other) == 1

    assert await stores.other.load_scenario(2) is None
    assert await stores.other.list_scenarios("s1") == (StoredScenario(1, WRITTEN),)
    assert await stores.other.update_scenario(StoredScenario(2, WRITTEN)) is False
    assert await stores.other.save_scenario_files(StoredScenario(2, WRITTEN), FILES) is False
    assert await stores.store.load_scenario(1) == unwritten(1)
    assert await stores.store.add_scenario(SCENARIO) == 3


async def test_deleting_a_session_deletes_its_scenarios_and_their_ids_arent_given_again(
    stores: Stores,
) -> None:
    store = stores.store
    await store.add_scenario(replace(SCENARIO, session_id="s2"))
    await store.add_scenario(SCENARIO)
    await add_written(store)
    await stores.other.add_scenario(SCENARIO)

    await store.delete("s1")

    assert await store.list_scenarios("s1") == ()
    assert await store.load_scenario(3) is None
    assert await store.list_scenarios("s2") == (
        StoredScenario(1, replace(SCENARIO, session_id="s2")),
    )
    assert await stores.other.list_scenarios("s1") == (StoredScenario(1, SCENARIO),)
    assert await store.add_scenario(SCENARIO) == 4


async def test_commands_read_for_several_ids_give_each_one_held_by_id_without_others(
    stores: Stores,
) -> None:
    first = await add_written(stores.store)
    unwritten_id = await stores.store.add_scenario(SCENARIO)
    third = await add_written(stores.store, replace(WRITTEN, title="A third"))
    await add_written(stores.other)

    commands = await stores.store.read_scenario_commands((third, 9, first, unwritten_id))

    assert commands == (
        ScenarioCommand(StoredScenario(first, WRITTEN), FILES.command),
        ScenarioCommand(StoredScenario(unwritten_id, SCENARIO), ()),
        ScenarioCommand(StoredScenario(third, replace(WRITTEN, title="A third")), FILES.command),
    )
    assert await stores.store.read_scenario_commands((9,)) == ()


def test_commands_for_many_ids_are_read_in_one_query(
    connection: sqlite3.Connection,
) -> None:
    ids = [sqlite_scenarios.add(connection, "w1", SCENARIO, ()) for _ in range(3)]
    statements: list[str] = []
    connection.set_trace_callback(statements.append)

    commands = sqlite_scenarios.read_commands(connection, "w1", (*ids, 99))

    assert [command.stored.id for command in commands] == ids
    assert len(statements) == 1


async def test_commands_read_while_a_rows_files_cant_be_decoded(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    with database(state) as connection:
        connection.execute("UPDATE scenarios SET files = ?", (f'{{"{MARKER}',))

    assert await store.read_scenario_commands((scenario_id,)) == (
        ScenarioCommand(StoredScenario(scenario_id, WRITTEN), FILES.command),
    )


@pytest.mark.parametrize(
    ("column", "value"), [("command", f'"{MARKER}"'), ("status", "gone"), ("needs", MARKER)]
)
async def test_commands_whose_row_isnt_valid_fail_to_read_naming_it_without_its_text(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str
) -> None:
    store = await open_store(workspace)
    await add_written(store)
    with database(state) as connection:
        connection.execute(f"UPDATE scenarios SET {column} = ?", (value,))

    with pytest.raises(ReadFailed, match="the scenario S1 isn't a valid scenario") as read:
        await store.read_scenario_commands((1,))
    assert MARKER not in str(read.value)


async def test_the_fakes_failing_scenario_writes_fail_as_storage() -> None:
    store = FakeStore()
    store.scenario_failure = "disk I/O error"

    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.add_scenario(SCENARIO)
    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.update_scenario(StoredScenario(1, SCENARIO))
    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.update_scenarios([StoredScenario(1, SCENARIO)])
    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.save_scenario_files(StoredScenario(1, SCENARIO), FILES)
    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.save_scenario_outputs({1: LastRun(MARKER, SEED)})
    assert store.scenarios == {}
    assert store.scenario_files == {}


async def test_the_fakes_failing_output_saves_fail_as_storage_and_nothing_else() -> None:
    store = FakeStore()
    store.scenario_output_failure = "disk I/O error"

    scenario_id = await add_written(store)
    with pytest.raises(StorageFailed, match="disk I/O error"):
        await store.save_scenario_outputs({scenario_id: LastRun(MARKER, SEED)})

    assert await store.load_scenario(scenario_id) == written(scenario_id)
    assert store.scenario_output_writes == []


async def test_the_fakes_failing_scenario_reads_fail_as_reads() -> None:
    store = FakeStore()
    store.scenario_read_failure = "disk I/O error"

    with pytest.raises(ReadFailed, match="disk I/O error"):
        await store.load_scenario(1)
    with pytest.raises(ReadFailed, match="disk I/O error"):
        await store.read_scenario_commands((1,))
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
    with pytest.raises(StorageFailed, match="Couldn't update the scenarios in"):
        await view.update_scenarios([StoredScenario(1, SCENARIO)])
    with pytest.raises(StorageFailed, match="Couldn't save the files of the scenario S1 in"):
        await view.save_scenario_files(StoredScenario(1, SCENARIO), FILES)
    with pytest.raises(StorageFailed, match="Couldn't save the scenarios' last outputs in"):
        await view.save_scenario_outputs({1: LastRun(MARKER, SEED)})


async def test_scenario_reads_once_the_store_is_closed_fail_as_reads(store: SqliteStore) -> None:
    await store.close()
    view = store.workspace_view("w1")
    with pytest.raises(ReadFailed, match="Couldn't read the scenario S1 from"):
        await view.load_scenario(1)
    with pytest.raises(ReadFailed, match="Couldn't read the scenarios' commands from"):
        await view.read_scenario_commands((1,))
    with pytest.raises(ReadFailed, match="Couldn't list the session s1's scenarios in"):
        await view.list_scenarios("s1")


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("needs", f'{{"{MARKER}": 1}}'),
        ("needs", f'["{MARKER}'),
        ("approval", "maybe"),
        ("status", "gone"),
        ("at", "yesterday"),
        ("fix_attempts", "many"),
    ],
)
async def test_a_scenario_row_whose_state_isnt_valid_fails_to_read_naming_it_without_its_files(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str | int
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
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


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("files", f'["{MARKER}"]'),
        ("files", f'{{"{MARKER}'),
        ("files", f'{{"a.py": ["{MARKER}"]}}'),
        ("files", 7),
        ("command", f'"{MARKER}"'),
        ("command", f'[1, "{MARKER}"]'),
    ],
)
async def test_undecodable_files_fail_loading_without_their_text_but_not_listing(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str | int
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    with database(state) as connection:
        connection.execute(f"UPDATE scenarios SET {column} = ?", (value,))

    with pytest.raises(ReadFailed, match="the scenario S1 isn't a valid scenario") as loaded:
        await store.load_scenario(scenario_id)
    assert MARKER not in str(loaded.value)
    assert await store.list_scenarios("s1") == (StoredScenario(scenario_id, WRITTEN),)


@pytest.mark.parametrize("value", ["-1", "eleven", str(2**SCENARIO_SEED_BITS)])
async def test_an_undecodable_last_seed_fails_loading_but_not_listing(
    open_store: Opener, state: Path, workspace: Path, value: str
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    with database(state) as connection:
        connection.execute("UPDATE scenarios SET last_output = 'E', last_seed = ?", (value,))

    with pytest.raises(ReadFailed, match="the scenario S1 isn't a valid scenario"):
        await store.load_scenario(scenario_id)
    assert await store.list_scenarios("s1") == (StoredScenario(scenario_id, WRITTEN),)


@pytest.mark.parametrize("seed", [0, 2**SCENARIO_SEED_BITS - 1])
async def test_a_stored_last_seed_within_the_seed_width_loads(
    open_store: Opener, state: Path, workspace: Path, seed: int
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    with database(state) as connection:
        connection.execute("UPDATE scenarios SET last_output = 'E', last_seed = ?", (str(seed),))

    loaded = await store.load_scenario(scenario_id)

    assert loaded is not None and loaded.last_seed == seed


async def test_status_only_updates_never_write_the_files_or_command_columns(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_written(store)
    with database(state) as connection:
        connection.execute(
            """CREATE TRIGGER no_file_writes BEFORE UPDATE OF files, command ON scenarios
            BEGIN SELECT RAISE(ABORT, 'files written'); END"""
        )

    passing = StoredScenario(scenario_id, replace(WRITTEN, status="passing"))
    assert await store.update_scenario(passing) is True
    with pytest.raises(StorageFailed, match="files written"):
        await store.save_scenario_files(passing, FILES)

    assert await store.load_scenario(scenario_id) == written(scenario_id, passing.scenario)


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
    other_id = await add_written(other)

    await registry.purge(store.workspace_id)

    assert await other.load_scenario(other_id) == written(other_id)
    with database(state) as connection:
        for table in ("scenarios", "scenario_counters"):
            assert connection.execute(
                f"SELECT count(*) FROM {table} WHERE workspace_id = ?", (store.workspace_id,)
            ).fetchone() == (0,)


async def test_outputs_saved_at_once_load_with_their_scenarios_and_are_cleared_by_none(
    stores: Stores,
) -> None:
    store = stores.store
    first = await add_written(store)
    second = await add_written(store)

    assert (
        await store.save_scenario_outputs(
            {first: LastRun(f"E   {MARKER}", SEED), second: LastRun("E   other", 22)}
        )
        == 2
    )
    saved = await store.load_scenario(first)
    assert await store.save_scenario_outputs({first: None, second: LastRun("E   other", 22)}) == 1
    cleared = await store.load_scenario(first)
    kept = await store.load_scenario(second)

    assert saved == LoadedScenario(StoredScenario(first, WRITTEN), FILES, f"E   {MARKER}", SEED)
    assert cleared == written(first)
    assert kept is not None and (kept.last_output, kept.last_seed) == ("E   other", 22)


async def test_a_new_seed_with_the_same_output_changes_the_row(stores: Stores) -> None:
    store = stores.store
    scenario_id = await add_written(store)
    await store.save_scenario_outputs({scenario_id: LastRun(MARKER, 11)})

    assert await store.save_scenario_outputs({scenario_id: LastRun(MARKER, 22)}) == 1
    loaded = await store.load_scenario(scenario_id)
    assert loaded is not None and (loaded.last_output, loaded.last_seed) == (MARKER, 22)


async def test_outputs_unchanged_or_none_given_change_no_row(stores: Stores) -> None:
    store = stores.store
    failing = await add_written(store)
    passing = await add_written(store)
    await store.save_scenario_outputs({failing: LastRun(MARKER, SEED)})

    assert await store.save_scenario_outputs({failing: LastRun(MARKER, SEED), passing: None}) == 0
    assert await store.save_scenario_outputs({}) == 0
    loaded = await store.load_scenario(failing)
    assert loaded is not None and loaded.last_output == MARKER


async def test_saving_unchanged_outputs_updates_no_row_in_the_database(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    failing = await add_written(store)
    passing = await add_written(store)
    await store.save_scenario_outputs({failing: LastRun(MARKER, SEED)})
    with database(state) as connection:
        connection.execute(
            """CREATE TRIGGER no_output_writes BEFORE UPDATE OF last_output ON scenarios
            BEGIN SELECT RAISE(ABORT, 'output written'); END"""
        )

    assert await store.save_scenario_outputs({failing: LastRun(MARKER, SEED), passing: None}) == 0
    with pytest.raises(StorageFailed, match="output written"):
        await store.save_scenario_outputs({failing: None, passing: None})
    loaded = await store.load_scenario(failing)
    assert loaded is not None and loaded.last_output == MARKER


async def test_a_status_only_update_and_a_files_save_leave_the_output_and_seed_as_they_were(
    stores: Stores,
) -> None:
    store = stores.store
    scenario_id = await add_written(store)
    await store.save_scenario_outputs({scenario_id: LastRun(MARKER, SEED)})
    failing = StoredScenario(scenario_id, replace(WRITTEN, status="failing"))

    await store.update_scenario(failing)
    after_update = await store.load_scenario(scenario_id)
    await store.save_scenario_files(failing, FILES)
    after_save = await store.load_scenario(scenario_id)

    assert after_update is not None and after_update.last_output == MARKER
    assert after_update.last_seed == SEED
    assert after_save is not None and after_save.last_output == MARKER
    assert after_save.last_seed == SEED


async def test_the_output_of_a_scenario_the_workspace_hasnt_isnt_saved(stores: Stores) -> None:
    scenario_id = await add_written(stores.other)

    assert await stores.store.save_scenario_outputs({scenario_id + 1: LastRun(MARKER, SEED)}) == 0
    assert await stores.store.save_scenario_outputs({scenario_id: LastRun(MARKER, SEED)}) == 0
    loaded = await stores.other.load_scenario(scenario_id)
    assert loaded is not None and loaded.last_output is None


async def test_scenarios_updated_at_once_load_with_their_new_states_leaving_the_rest(
    stores: Stores,
) -> None:
    store = stores.store
    first, second, third = (
        await add_written(store),
        await add_written(store),
        await add_written(store),
    )
    failing = StoredScenario(first, replace(WRITTEN, status="failing"))
    passing = StoredScenario(third, replace(WRITTEN, status="passing", fix_attempts=1))

    assert await store.update_scenarios([failing, passing]) == {first, third}

    assert await store.load_scenario(first) == LoadedScenario(failing, FILES)
    assert await store.load_scenario(second) == written(second)
    assert await store.load_scenario(third) == LoadedScenario(passing, FILES)


async def test_updating_many_refuses_a_scenario_unknown_or_another_sessions_and_saves_the_rest(
    stores: Stores,
) -> None:
    store = stores.store
    kept, other = await add_written(store), await add_written(stores.other)
    moved = StoredScenario(kept, replace(WRITTEN, session_id="s2", status="passing"))
    unknown = StoredScenario(other + 5, WRITTEN)
    failing = StoredScenario(kept, replace(WRITTEN, status="failing"))

    assert await store.update_scenarios([moved, unknown]) == frozenset()
    assert await store.load_scenario(kept) == written(kept)
    assert await store.load_scenario(other + 5) is None
    assert await store.update_scenarios([unknown, failing]) == {kept}
    assert await store.load_scenario(kept) == LoadedScenario(failing, FILES)


async def test_updating_many_with_unchanged_states_still_finds_them(stores: Stores) -> None:
    store = stores.store
    scenario_id = await add_written(store)

    assert await store.update_scenarios([StoredScenario(scenario_id, WRITTEN)]) == {scenario_id}
    assert await store.update_scenarios([]) == frozenset()
    assert await store.load_scenario(scenario_id) == written(scenario_id)


async def test_updating_many_writes_no_row_whose_state_is_unchanged(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    unchanged, changing = await add_written(store), await add_written(store)
    with database(state) as connection:
        connection.execute(
            f"""CREATE TRIGGER no_unchanged_writes BEFORE UPDATE ON scenarios
            WHEN OLD.id = {unchanged} BEGIN SELECT RAISE(ABORT, 'unchanged row written'); END"""
        )
    failing = StoredScenario(changing, replace(WRITTEN, status="failing"))

    written_ids = await store.update_scenarios([StoredScenario(unchanged, WRITTEN), failing])

    assert written_ids == {unchanged, changing}
    assert await store.load_scenario(changing) == LoadedScenario(failing, FILES)


async def test_the_fakes_update_of_many_writes_only_the_changed_rows() -> None:
    store = FakeStore()
    unchanged, changing = await add_written(store), await add_written(store)
    failing = StoredScenario(changing, replace(WRITTEN, status="failing"))

    await store.update_scenarios([StoredScenario(unchanged, WRITTEN), failing])

    assert store.scenario_state_writes == [frozenset({changing})]


async def test_a_failed_update_of_many_saves_none_of_them(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    first, second = await add_written(store), await add_written(store)
    with database(state) as connection:
        connection.execute(
            f"""CREATE TRIGGER no_second_write BEFORE UPDATE ON scenarios
            WHEN OLD.id = {second} BEGIN SELECT RAISE(ABORT, 'disk full'); END"""
        )
    changed = [
        StoredScenario(scenario_id, replace(WRITTEN, status="passing"))
        for scenario_id in (first, second)
    ]

    with pytest.raises(StorageFailed, match="disk full"):
        await store.update_scenarios(changed)
    assert await store.load_scenario(first) == written(first)
