import asyncio
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.ports import StorageFailed
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.domain.scenarios import (
    Scenario,
    ScenarioRefused,
    StoredScenario,
    approve_scenario,
    describe_scenario,
    dispute_scenario,
    record_scenario_run,
    retire_scenario,
    wait_scenario,
)
from orbit.protocol import INTERNAL, PLANNER_SCENARIO_AUTHOR, ErrorOccurred, Event, ScenarioChanged
from orbit.tracing import NoSpan, use_span
from tests.agent_fakes import FakeStore
from tests.waiting import eventually

SESSION = "s1"

SCENARIO = Scenario(
    session_id=SESSION,
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("3",),
    author=PLANNER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
    files={".orbit-hidden/test_login.py": "assert 'hidden-marker-91d4'\n"},
    command=("pytest", ".orbit-hidden/test_login.py"),
)
SECOND = replace(SCENARIO, title="A fresh login is let in")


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
    assert store.scenarios[2] == SECOND
    assert published == [describe_scenario(added)]
    assert [shown.scenario_id for shown in scenarios.snapshot] == [1, 2]


async def test_approving_a_scenario_saves_shows_and_publishes_it_approved() -> None:
    store = FakeStore()
    scenarios, published = await opened_with(store, SCENARIO)
    approved = await scenarios.change(1, approve_scenario)
    assert isinstance(approved, StoredScenario)
    assert store.scenarios[1].approval == "approved"
    assert [shown.approval for shown in scenarios.snapshot] == ["approved"]
    assert published == [describe_scenario(approved)]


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
