from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, SessionStore, StorageFailed
from orbit.agent.domain.scenario_history import (
    MAX_SCENARIO_STEPS,
    ChangedScenario,
    ScenarioStep,
    build_proposed_step,
    build_step,
    build_unrecorded_step,
)
from orbit.agent.domain.scenarios import ScenarioFiles, StoredScenario
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import SCENARIO
from tests.store_views import Opener, database

AT = datetime(2027, 1, 1, 9, 0, 0, 120, tzinfo=UTC)
PASSED = build_step(AT, "ran", result="passed")
FAILED = build_step(AT, "ran", result="failed")
APPROVED = replace(SCENARIO, approval="approved", approved_by="owner")
FILES = ScenarioFiles({"test_login.py": "assert 1\n"}, ("pytest",))


def at(minutes: int) -> datetime:
    return AT + timedelta(minutes=minutes)


def ran(minutes: int, step: ScenarioStep = PASSED) -> ScenarioStep:
    return replace(step, at=at(minutes))


@pytest.fixture(params=["fake", "sqlite"])
async def store(
    request: pytest.FixtureRequest, open_store: Opener, workspace: Path
) -> SessionStore:
    if request.param == "fake":
        return FakeStore()
    return await open_store(workspace)


async def add_proposed(store: SessionStore) -> int:
    return await store.add_scenario(SCENARIO, (build_proposed_step(SCENARIO),))


async def test_a_scenario_added_with_its_proposed_step_lists_that_step(
    store: SessionStore,
) -> None:
    scenario_id = await add_proposed(store)

    assert await store.list_scenario_steps("s1", scenario_id) == (build_proposed_step(SCENARIO),)


async def test_an_update_adds_the_steps_its_change_takes_after_those_kept(
    store: SessionStore,
) -> None:
    scenario_id = await add_proposed(store)
    approved = build_step(at(1), "approved", words="owner")

    assert await store.update_scenario(ChangedScenario(scenario_id, APPROVED, (approved,)))

    assert await store.list_scenario_steps("s1", scenario_id) == (
        build_proposed_step(SCENARIO),
        approved,
    )


async def test_an_update_of_a_state_alone_adds_no_step(store: SessionStore) -> None:
    scenario_id = await add_proposed(store)

    assert await store.update_scenario(StoredScenario(scenario_id, APPROVED))

    assert await store.list_scenario_steps("s1", scenario_id) == (build_proposed_step(SCENARIO),)


async def test_saving_files_adds_the_written_step_with_its_task(store: SessionStore) -> None:
    scenario_id = await store.add_scenario(SCENARIO)
    written = build_step(at(1), "written", task_id="7")
    saved = replace(SCENARIO, writing="written", write_attempts=1)

    assert await store.save_scenario_files(ChangedScenario(scenario_id, saved, (written,)), FILES)

    assert await store.list_scenario_steps("s1", scenario_id) == (written,)


async def test_a_steps_time_task_words_count_and_result_read_back_as_written(
    store: SessionStore,
) -> None:
    scenario_id = await store.add_scenario(SCENARIO)
    queued = build_step(at(1), "fix_queued", task_id="12", words="code: wrong")
    unrecorded = build_unrecorded_step(at(2), "killed")

    assert await store.add_scenario_steps(scenario_id, (queued, unrecorded))

    assert await store.list_scenario_steps("s1", scenario_id) == (queued, unrecorded)


async def test_three_passes_in_a_row_leave_one_step_counting_three_at_the_last_time(
    store: SessionStore,
) -> None:
    scenario_id = await store.add_scenario(SCENARIO)
    passing = replace(SCENARIO, status="passing")

    for minutes in range(3):
        stepped = ChangedScenario(scenario_id, passing, (ran(minutes),))
        assert await store.update_scenarios([stepped]) == {scenario_id}

    assert await store.list_scenario_steps("s1", scenario_id) == (
        replace(PASSED, at=at(2), count=3),
    )


async def test_a_failure_between_passes_starts_a_new_step(store: SessionStore) -> None:
    scenario_id = await store.add_scenario(SCENARIO)

    for step in (ran(0), ran(1, FAILED), ran(2)):
        await store.update_scenario(ChangedScenario(scenario_id, SCENARIO, (step,)))

    assert await store.list_scenario_steps("s1", scenario_id) == (
        ran(0),
        ran(1, FAILED),
        ran(2),
    )


async def test_the_step_past_the_limit_drops_the_oldest_keeping_exactly_the_limit(
    store: SessionStore,
) -> None:
    scenario_id = await store.add_scenario(SCENARIO)
    history = tuple(build_step(at(n), "retired") for n in range(MAX_SCENARIO_STEPS))
    await store.add_scenario_steps(scenario_id, history)
    newest = build_step(at(MAX_SCENARIO_STEPS), "edited")

    await store.update_scenario(ChangedScenario(scenario_id, SCENARIO, (newest,)))

    kept = await store.list_scenario_steps("s1", scenario_id)
    assert len(kept) == MAX_SCENARIO_STEPS
    assert kept == (*history[1:], newest)


async def test_trimming_a_full_history_in_a_shared_update_keeps_a_short_one_whole(
    store: SessionStore,
) -> None:
    full = await store.add_scenario(SCENARIO)
    short = await store.add_scenario(SCENARIO)
    history = tuple(build_step(at(n), "retired") for n in range(MAX_SCENARIO_STEPS))
    few = tuple(build_step(at(MAX_SCENARIO_STEPS + n), "retired") for n in range(3))
    await store.add_scenario_steps(full, history)
    await store.add_scenario_steps(short, few)
    newest = build_step(at(2 * MAX_SCENARIO_STEPS), "edited")

    await store.update_scenarios(
        [ChangedScenario(full, SCENARIO, (newest,)), ChangedScenario(short, SCENARIO, (newest,))]
    )

    assert await store.list_scenario_steps("s1", full) == (*history[1:], newest)
    assert await store.list_scenario_steps("s1", short) == (*few, newest)


async def test_each_scenario_keeps_its_own_history(store: SessionStore) -> None:
    first = await store.add_scenario(SCENARIO)
    second = await store.add_scenario(SCENARIO)

    await store.update_scenarios(
        [ChangedScenario(first, SCENARIO, (ran(0),)), ChangedScenario(second, SCENARIO, (ran(1),))]
    )

    assert await store.list_scenario_steps("s1", first) == (ran(0),)
    assert await store.list_scenario_steps("s1", second) == (ran(1),)


async def test_steps_for_a_scenario_the_workspace_hasnt_are_left_unwritten(
    store: SessionStore,
) -> None:
    assert await store.add_scenario_steps(4, (PASSED,)) is False
    assert await store.update_scenario(ChangedScenario(4, SCENARIO, (PASSED,))) is False
    assert await store.list_scenario_steps("s1", 4) == ()


async def test_another_sessions_scenario_lists_no_history(store: SessionStore) -> None:
    scenario_id = await add_proposed(store)

    assert await store.list_scenario_steps("s2", scenario_id) == ()


async def test_deleting_the_session_deletes_its_scenarios_histories(store: SessionStore) -> None:
    kept_id = await store.add_scenario(
        replace(SCENARIO, session_id="s2"), (build_proposed_step(SCENARIO),)
    )
    scenario_id = await add_proposed(store)

    await store.delete("s1")

    assert await store.list_scenario_steps("s1", scenario_id) == ()
    assert await store.list_scenario_steps("s2", kept_id) == (build_proposed_step(SCENARIO),)


async def test_a_failed_save_of_a_fake_writes_neither_the_change_nor_its_step() -> None:
    store = FakeStore()
    scenario_id = await add_proposed(store)
    store.scenario_failure = "disk full"

    with pytest.raises(StorageFailed):
        await store.update_scenario(ChangedScenario(scenario_id, APPROVED, (PASSED,)))

    assert store.scenarios[scenario_id] == SCENARIO
    assert await store.list_scenario_steps("s1", scenario_id) == (build_proposed_step(SCENARIO),)


async def test_a_step_the_database_refuses_leaves_the_scenarios_change_unsaved_too(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_proposed(store)
    with database(state) as connection:
        connection.execute(
            "CREATE TRIGGER refuse_steps BEFORE INSERT ON scenario_history"
            " BEGIN SELECT RAISE(ABORT, 'no room'); END"
        )

    with pytest.raises(StorageFailed):
        await store.update_scenario(ChangedScenario(scenario_id, APPROVED, (PASSED,)))
    with pytest.raises(StorageFailed):
        await store.update_scenarios([ChangedScenario(scenario_id, APPROVED, (PASSED,))])

    assert await store.list_scenarios("s1") == (StoredScenario(scenario_id, SCENARIO),)
    assert await store.list_scenario_steps("s1", scenario_id) == (build_proposed_step(SCENARIO),)


async def test_steps_survive_reopening_the_store(open_store: Opener, workspace: Path) -> None:
    store = await open_store(workspace)
    scenario_id = await add_proposed(store)
    approved = build_step(at(1), "approved", words="standing")
    await store.update_scenario(ChangedScenario(scenario_id, APPROVED, (approved,)))
    await store.close()

    reopened = await open_store(workspace)

    assert await reopened.list_scenario_steps("s1", scenario_id) == (
        build_proposed_step(SCENARIO),
        approved,
    )


async def test_a_store_from_before_histories_were_kept_opens_with_every_scenario_and_none(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await store.add_scenario(APPROVED)
    await store.close()
    with database(state) as connection:
        connection.execute("ALTER TABLE recipe_images DROP COLUMN verify")
        connection.execute("DROP TABLE finding_details")
        connection.execute("DROP TABLE scenario_history")
        connection.execute(
            "DELETE FROM schema_version"
            " WHERE version > (SELECT max(version) - 3 FROM schema_version)"
        )

    reopened = await open_store(workspace)

    assert await reopened.list_scenarios("s1") == (StoredScenario(scenario_id, APPROVED),)
    assert await reopened.list_scenario_steps("s1", scenario_id) == ()


async def test_a_step_row_that_isnt_a_valid_step_is_read_as_a_failed_read_naming_the_scenario(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    scenario_id = await add_proposed(store)
    with database(state) as connection:
        connection.execute("UPDATE scenario_history SET kind = 'danced'")

    with pytest.raises(ReadFailed, match="scenario S1"):
        await store.list_scenario_steps("s1", scenario_id)
