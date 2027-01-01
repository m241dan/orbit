import asyncio
from dataclasses import dataclass, field, replace

import pytest

from orbit.agent.application.ports import ReadFailed, StorageFailed
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.domain.scenario_tools import MAX_LIVE_SCENARIOS, TOO_MANY_LIVE
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioRefused,
    StoredScenario,
    approve_scenario,
    describe_scenario,
    dispute_scenario,
    record_scenario_run,
    retire_scenario,
    wait_scenario,
)
from orbit.agent.domain.verification import MAX_FALLBACK_FIXES
from orbit.execution import ignore_awaited
from orbit.protocol import INTERNAL, PLANNER_SCENARIO_AUTHOR, ErrorOccurred, Event, ScenarioChanged
from orbit.tracing import NoSpan, use_span
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.scenario_helpers import add_written_scenario
from tests.waiting import eventually

SESSION = "s1"

SCENARIO = replace(LATE_LOGIN, needs=("3",), author=PLANNER_SCENARIO_AUTHOR)
SECOND = replace(SCENARIO, title="A fresh login is let in")
WRITTEN = ScenarioFiles(
    {".orbit-hidden/test_login.py": "assert 'hidden-marker-91d4'\n"},
    ("pytest", ".orbit-hidden/test_login.py"),
)


@dataclass(frozen=True, eq=False)
class ErrorSpan(NoSpan):
    errors: list[str] = field(default_factory=list)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)


class HeldStore(FakeStore):
    """A store whose first update of a scenario waits for :attr:`gate`, noting it began in
    :attr:`updating`."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.updating = asyncio.Event()
        self.updates = 0

    async def update_scenario(self, stored: StoredScenario) -> bool:
        self.updates += 1
        if self.updates == 1:
            self.updating.set()
            await self.gate.wait()
        return await super().update_scenario(stored)


class NoFileWrites(FakeStore):
    """A store that fails every save of a scenario's files, noting each state update."""

    def __init__(self) -> None:
        super().__init__()
        self.updated: list[StoredScenario] = []

    async def update_scenario(self, stored: StoredScenario) -> bool:
        self.updated.append(stored)
        return await super().update_scenario(stored)

    async def save_scenario_files(self, stored: StoredScenario, written: ScenarioFiles) -> bool:
        raise AssertionError("a status-only change saved files")


def scenarios_in(store: FakeStore) -> tuple[Scenarios, list[Event]]:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    return Scenarios(store, publish), published


async def opened_with(store: FakeStore, *added: Scenario) -> tuple[Scenarios, list[Event]]:
    scenarios, published = scenarios_in(store)
    await scenarios.open(SESSION)
    for scenario in added:
        await scenarios.add(scenario)
    published.clear()
    return scenarios, published


async def test_an_added_scenario_is_saved_then_published_once_with_its_new_id() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    added = await scenarios.add(SECOND)
    assert added == StoredScenario(2, SECOND)
    assert isinstance(added, StoredScenario)
    assert store.scenarios[2] == SECOND
    assert published == [describe_scenario(added, None, MAX_FALLBACK_FIXES)]
    assert [shown.scenario_id for shown in scenarios.snapshot] == [1, 2]


async def test_approving_a_scenario_saves_shows_and_publishes_it_approved() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    approved = await scenarios.change(1, approve_scenario)
    assert isinstance(approved, StoredScenario)
    assert store.scenarios[1].approval == "approved"
    assert [shown.approval for shown in scenarios.snapshot] == ["approved"]
    assert published == [describe_scenario(approved, None, MAX_FALLBACK_FIXES)]


async def test_a_refused_change_saves_and_publishes_nothing_and_is_returned() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    await scenarios.change(1, retire_scenario)
    published.clear()
    store.scenario_failure = "a save was tried"
    refused = await scenarios.change(1, dispute_scenario)
    assert refused == ScenarioRefused("Scenario S1 is retired.")
    assert published == []
    assert store.scenarios[1].status == "retired"


async def test_changing_a_scenario_there_is_none_of_is_refused_by_name() -> None:
    scenarios, published = await opened_with(FakeStore(), SCENARIO)
    assert await scenarios.change(9, approve_scenario) == ScenarioRefused("No scenario S9.")
    assert published == []


async def test_a_change_the_store_no_longer_has_the_scenario_for_is_refused_unshown() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    store.scenarios.clear()
    assert await scenarios.change(1, approve_scenario) == ScenarioRefused("No scenario S1.")
    assert ([shown.approval for shown in scenarios.snapshot], published) == (["draft"], [])


async def test_a_change_leaving_the_scenario_as_it_was_saves_and_publishes_nothing() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    store.scenario_failure = "a save was tried"
    unchanged = await scenarios.change(1, wait_scenario)
    assert unchanged == StoredScenario(1, SCENARIO)
    assert published == []


async def test_a_failed_save_raises_leaving_the_snapshot_and_frontends_as_they_were() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    before = scenarios.snapshot
    store.scenario_failure = "disk full"
    with pytest.raises(StorageFailed, match="disk full"):
        await scenarios.change(1, approve_scenario)
    assert (scenarios.snapshot, published) == (before, [])


async def test_a_failed_add_raises_showing_and_publishing_nothing() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store)
    store.scenario_failure = "disk full"
    with pytest.raises(StorageFailed, match="disk full"):
        await scenarios.add(SCENARIO)
    assert (scenarios.snapshot, published) == ((), [])


async def test_two_changes_at_once_are_both_made_the_second_on_the_firsts_result() -> None:
    store = HeldStore()
    scenarios, published = await opened_with(store, SCENARIO)
    first = asyncio.create_task(scenarios.change(1, approve_scenario))
    await asyncio.wait_for(store.updating.wait(), 5)
    second = asyncio.create_task(scenarios.change(1, lambda s: record_scenario_run(s, "failed")))
    await eventually(lambda: store.updates == 1 and not second.done())
    store.gate.set()
    await asyncio.wait_for(asyncio.gather(first, second), 5)
    assert (store.scenarios[1].approval, store.scenarios[1].status) == ("approved", "failing")
    assert [(e.approval, e.status) for e in published if isinstance(e, ScenarioChanged)] == [
        ("approved", "waiting"),
        ("approved", "failing"),
    ]


async def test_opening_a_session_takes_on_its_scenarios_alone_in_order() -> None:
    store = FakeStore()
    await store.add_scenario(SCENARIO)
    await store.add_scenario(replace(SCENARIO, session_id="other"))
    await store.add_scenario(SECOND)
    scenarios, published = scenarios_in(store)
    await scenarios.open(SESSION)
    assert [shown.scenario_id for shown in scenarios.snapshot] == [1, 3]
    assert published == []


async def test_opening_another_session_replaces_the_scenarios_held() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    await store.add_scenario(replace(SECOND, session_id="other"))
    await scenarios.open("other")
    assert [shown.title for shown in scenarios.snapshot] == [SECOND.title]


async def test_scenarios_that_cant_be_read_open_as_none_with_an_error_published_and_traced() -> (
    None
):
    store = FakeStore()
    await store.add_scenario(SCENARIO)
    store.scenario_read_failure = "database locked"
    scenarios, published = scenarios_in(store)
    span = ErrorSpan("scenarios")
    with use_span(span):
        await scenarios.open(SESSION)
    message = "The scenarios couldn't be read, so none are shown: database locked"
    assert scenarios.snapshot == ()
    assert published == [ErrorOccurred(code=INTERNAL, message=message)]
    assert span.errors == [message]


async def test_the_open_sessions_scenarios_are_read_as_held() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    store.scenario_read_failure = "database locked"
    assert await scenarios.read(SESSION) == scenarios.snapshot


async def test_another_sessions_scenarios_are_read_from_the_store() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    await store.add_scenario(replace(SECOND, session_id="other"))
    assert [shown.title for shown in await scenarios.read("other")] == [SECOND.title]


async def test_another_sessions_scenarios_that_cant_be_read_are_none_traced() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    store.scenario_read_failure = "database locked"
    span = ErrorSpan("scenarios")
    with use_span(span):
        assert await scenarios.read("other") == ()
    assert published == []
    assert span.errors == ["The scenarios couldn't be read, so none are shown: database locked"]


async def test_reopening_a_session_takes_on_its_scenarios_and_publishes_each_in_order() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    await store.add_scenario(SECOND)
    await scenarios.reopen(SESSION)
    assert [shown.title for shown in scenarios.snapshot] == [SCENARIO.title, SECOND.title]
    assert published == list(scenarios.snapshot)


async def test_scenarios_that_cant_be_reread_hold_none_with_one_error_published() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    store.scenario_read_failure = "database locked"
    await scenarios.reopen(SESSION)
    message = "The scenarios couldn't be read, so none are shown: database locked"
    assert scenarios.snapshot == ()
    assert published == [ErrorOccurred(code=INTERNAL, message=message)]


async def test_saving_files_stores_them_with_the_state_then_publishes_the_state() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    saved = await scenarios.save_files(1, WRITTEN)
    expected = StoredScenario(1, replace(SCENARIO, writing="written", write_attempts=1))
    assert saved == expected
    assert store.scenario_files[1] == WRITTEN
    assert scenarios.stored == (expected,)
    assert published == [describe_scenario(expected, None, MAX_FALLBACK_FIXES)]


async def test_status_only_changes_update_the_state_alone_keeping_the_files() -> None:
    store = NoFileWrites()
    scenarios, _ = await opened_with(store, SCENARIO)
    store.scenario_files[1] = WRITTEN
    await scenarios.change(1, approve_scenario)
    await scenarios.change(1, lambda s: record_scenario_run(s, "passed"))
    assert [stored.scenario.status for stored in store.updated] == ["waiting", "passing"]
    assert store.scenario_files[1] == WRITTEN


async def test_a_refused_save_of_files_stores_and_publishes_nothing() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    await scenarios.change(1, retire_scenario)
    published.clear()
    refused = await scenarios.save_files(1, WRITTEN)
    assert refused == ScenarioRefused("Scenario S1 is retired.")
    assert (store.scenario_files, published) == ({}, [])


async def test_a_failed_save_of_files_raises_leaving_the_store_snapshot_and_frontends() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    before = scenarios.stored
    store.scenario_failure = "disk full"
    with pytest.raises(StorageFailed, match="disk full"):
        await scenarios.save_files(1, WRITTEN)
    assert (scenarios.stored, published) == (before, [])
    assert store.scenario_files == {}


async def test_the_open_sessions_scenario_loads_with_its_saved_files_from_the_store() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    saved = await scenarios.save_files(1, WRITTEN)
    assert isinstance(saved, StoredScenario)
    assert await scenarios.load(1) == LoadedScenario(saved, WRITTEN)


async def test_an_output_saved_is_never_published_and_another_sessions_isnt_saved() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    await store.add_scenario(replace(SECOND, session_id="other"))

    await scenarios.save_outputs({1: LastRun("E   assert 1 == 2", 11), 2: LastRun("E   other", 22)})

    assert store.scenario_outputs == {1: LastRun("E   assert 1 == 2", 11)}
    assert store.scenario_output_writes == [{1: LastRun("E   assert 1 == 2", 11)}]
    assert published == []


async def test_outputs_of_no_held_scenario_make_no_store_call() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    await store.add_scenario(replace(SECOND, session_id="other"))

    await scenarios.save_outputs({2: LastRun("E   other", 22), 9: None})
    await scenarios.save_outputs({})

    assert store.scenario_output_writes == []


async def test_another_sessions_scenario_doesnt_load() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    await store.add_scenario(replace(SECOND, session_id="other"))
    assert await scenarios.load(2) is None
    assert await scenarios.load(9) is None


async def test_a_scenario_that_cant_be_loaded_raises_the_read_failure() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    store.scenario_read_failure = "database locked"
    with pytest.raises(ReadFailed, match="database locked"):
        await scenarios.load(1)


async def test_the_open_sessions_scenarios_commands_are_read_without_another_sessions() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    saved = await scenarios.save_files(1, WRITTEN)
    await store.add_scenario(replace(SECOND, session_id="other"))
    assert isinstance(saved, StoredScenario)

    assert await scenarios.read_commands((1, 2, 9)) == (ScenarioCommand(saved, WRITTEN.command),)


async def test_reading_commands_of_no_open_sessions_scenario_reads_nothing_from_the_store() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    await store.add_scenario(replace(SECOND, session_id="other"))
    store.scenario_read_failure = "database locked"

    assert await scenarios.read_commands((2, 9)) == ()


async def test_commands_that_cant_be_read_raise_the_read_failure() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store, SCENARIO)
    store.scenario_read_failure = "database locked"
    with pytest.raises(ReadFailed, match="database locked"):
        await scenarios.read_commands((1,))


async def opened_at_cap(store: FakeStore, retired: int = 0) -> tuple[Scenarios, list[Event]]:
    for _ in range(MAX_LIVE_SCENARIOS - 1):
        await store.add_scenario(SCENARIO)
    for _ in range(retired):
        await store.add_scenario(replace(SCENARIO, status="retired"))
    return await opened_with(store, SCENARIO)


async def test_a_scenario_past_the_live_cap_is_refused_storing_and_publishing_nothing() -> None:
    store = FakeStore()
    scenarios, published = await opened_at_cap(store)
    assert await scenarios.add(SECOND) == ScenarioRefused(TOO_MANY_LIVE)
    assert len(store.scenarios) == MAX_LIVE_SCENARIOS
    assert (len(scenarios.stored), published) == (MAX_LIVE_SCENARIOS, [])


async def test_retired_scenarios_dont_count_toward_the_live_cap() -> None:
    store = FakeStore()
    scenarios, _ = await opened_at_cap(store, retired=3)
    await scenarios.change(1, retire_scenario)
    added = await scenarios.add(SECOND)
    assert isinstance(added, StoredScenario)


async def test_two_adds_at_once_one_below_the_cap_take_on_only_one() -> None:
    store = FakeStore()
    scenarios, _ = await opened_with(store)
    for _ in range(MAX_LIVE_SCENARIOS - 1):
        await scenarios.add(SCENARIO)
    both = await asyncio.gather(scenarios.add(SECOND), scenarios.add(SECOND))
    assert [isinstance(added, ScenarioRefused) for added in both] == [False, True]
    assert len(store.scenarios) == MAX_LIVE_SCENARIOS


async def test_a_saved_scenarios_files_reach_no_snapshot_or_event() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    await add_written_scenario(scenarios, SECOND, WRITTEN)
    shown = [event.model_dump_json() for event in (*published, *scenarios.snapshot)]
    assert not any("hidden-marker-91d4" in text or "pytest" in text for text in shown)


async def told_scenarios(store: FakeStore) -> tuple[Scenarios, list[StoredScenario]]:
    told: list[StoredScenario] = []
    scenarios = Scenarios(store, ignore_awaited)
    scenarios.changed = told.append
    await scenarios.open(SESSION)
    await scenarios.add(SCENARIO)
    return scenarios, told


async def test_each_change_saved_is_told_with_the_state_it_leaves() -> None:
    scenarios, told = await told_scenarios(FakeStore())
    approved = await scenarios.change(1, approve_scenario)
    saved = await scenarios.save_files(1, WRITTEN)
    assert told == [approved, saved]


async def test_a_change_refused_unchanged_or_unsaved_is_never_told() -> None:
    store = FakeStore()
    scenarios, told = await told_scenarios(store)
    await scenarios.change(9, approve_scenario)
    await scenarios.change(1, wait_scenario)
    store.scenario_failure = "disk full"
    with pytest.raises(StorageFailed, match="disk full"):
        await scenarios.change(1, approve_scenario)
    assert told == []


async def test_changing_many_saves_only_the_changed_in_one_write_and_publishes_each_once() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO, SECOND, SCENARIO)
    told: list[StoredScenario] = []
    alone: list[StoredScenario] = []
    scenarios.changed_together = told.append
    scenarios.changed = alone.append

    outcomes = await scenarios.change_many(
        {3: approve_scenario, 1: wait_scenario, 2: retire_scenario}
    )

    retired, approved = scenarios.find(2), scenarios.find(3)
    assert retired is not None and retired.scenario.status == "retired"
    assert approved is not None and approved.scenario.approval == "approved"
    assert outcomes == {3: approved, 1: StoredScenario(1, SCENARIO), 2: retired}
    assert store.scenario_state_writes == [frozenset({2, 3})]
    assert published == [
        describe_scenario(approved, None, MAX_FALLBACK_FIXES),
        describe_scenario(retired, None, MAX_FALLBACK_FIXES),
    ]
    assert (told, alone) == ([approved, retired], [])
    assert [shown.scenario_id for shown in scenarios.snapshot] == [1, 2, 3]
    assert scenarios.stored == (StoredScenario(1, SCENARIO), retired, approved)


async def test_changing_many_with_nothing_changed_calls_no_store() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    store.scenario_failure = "a save was tried"

    outcomes = await scenarios.change_many({1: wait_scenario, 9: approve_scenario})

    assert outcomes == {1: StoredScenario(1, SCENARIO), 9: ScenarioRefused("No scenario S9.")}
    assert (store.scenario_state_writes, published) == ([], [])


async def test_changing_many_the_store_no_longer_has_one_of_refuses_it_and_keeps_the_rest() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO, SECOND)
    del store.scenarios[1]

    outcomes = await scenarios.change_many({1: approve_scenario, 2: approve_scenario})

    approved = scenarios.find(2)
    assert approved is not None and approved.scenario.approval == "approved"
    assert outcomes == {1: ScenarioRefused("No scenario S1."), 2: approved}
    assert scenarios.find(1) == StoredScenario(1, SCENARIO)
    assert published == [describe_scenario(approved, None, MAX_FALLBACK_FIXES)]


async def test_a_failed_save_of_many_raises_leaving_every_one_and_the_frontends_as_they_were() -> (
    None
):
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO, SECOND)
    told: list[StoredScenario] = []
    scenarios.changed_together = told.append
    store.scenario_failure = "disk full"

    with pytest.raises(StorageFailed, match="disk full"):
        await scenarios.change_many({1: approve_scenario, 2: retire_scenario})

    assert scenarios.stored == (StoredScenario(1, SCENARIO), StoredScenario(2, SECOND))
    assert [scenarios.find(1), scenarios.find(2)] == list(scenarios.stored)
    assert (published, told) == ([], [])


async def test_each_scenario_goes_out_with_the_fix_limit_it_reads_as_it_goes() -> None:
    store = FakeStore()
    await store.add_scenario(replace(SCENARIO, session_id="s2"))
    scenarios, published = scenarios_in(store)
    scenarios.fix_limit = lambda: 5
    await scenarios.open(SESSION)
    await scenarios.add(SCENARIO)

    shown = [*published, *scenarios.snapshot, *await scenarios.read("s2")]

    assert [
        (event.fix_limit, event.write_limit)
        for event in shown
        if isinstance(event, ScenarioChanged)
    ] == [(5, 3)] * 3
