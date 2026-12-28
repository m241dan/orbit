import asyncio
from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenarios import (
    Scenario,
    ScenarioFiles,
    StoredScenario,
    approve_scenario,
)
from orbit.protocol import (
    INTERNAL,
    PLANNER_SCENARIO_AUTHOR,
    ErrorOccurred,
    Event,
    OwnershipOffered,
    ScenarioChanged,
    TakeOwnership,
)
from tests.agent_fakes import (
    ACCEPTED,
    OWNER,
    FakeLock,
    FakeStore,
    FakeTree,
    Ticks,
    events_until,
    host_for,
    send,
    session_for,
)
from tests.attach_fakes import OPEN, snapshot_in
from tests.connection_helpers import joined, received
from tests.waiting import eventually

SCENARIO = Scenario(
    session_id=OPEN,
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("3",),
    author=PLANNER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
)
SECOND = replace(SCENARIO, title="A fresh login is let in")


class GatedStore(FakeStore):
    """A store whose scenario reads wait for :attr:`gate`, noting one began in :attr:`listing`."""

    def __init__(self) -> None:
        super().__init__()
        self.listing = asyncio.Event()
        self.gate = asyncio.Event()

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        self.listing.set()
        await asyncio.wait_for(self.gate.wait(), 5)
        return await super().list_scenarios(session_id)


def is_offered(event: Event) -> bool:
    return isinstance(event, OwnershipOffered)


def changes_in(events: list[Event]) -> list[ScenarioChanged]:
    return [e for e in events if isinstance(e, ScenarioChanged)]


async def test_scenarios_read_at_start_reach_a_frontend_that_attached_during_the_read() -> None:
    store = GatedStore()
    await store.add_scenario(SCENARIO)
    host = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN)
    host.start_background()
    await asyncio.wait_for(store.listing.wait(), 5)
    connection = await joined(host, "viewer")
    before = await received(connection)
    store.gate.set()
    await eventually(lambda: host.scenarios.snapshot)
    after = await received(connection)
    await host.close()

    assert snapshot_in(before).scenarios == ()
    assert [(e.title, e.approval, e.status) for e in changes_in(after)] == [
        (SCENARIO.title, "draft", "waiting")
    ]


async def read_only_host(store: FakeStore) -> WorkspaceHost:
    host, _, _ = session_for(owner=OWNER, lock=FakeLock(free=True), tree=FakeTree(), store=store)
    await events_until(host, is_offered)
    await eventually(lambda: host.scenarios.snapshot, poll=0)
    return host


async def test_taking_over_shows_the_scenario_states_and_scenarios_the_owner_left() -> None:
    store = FakeStore()
    first = replace(SCENARIO, session_id="session-1")
    scenario_id = await store.add_scenario(first)
    host = await read_only_host(store)
    connection = await joined(host, "viewer", read=True)
    approved = approve_scenario(StoredScenario(scenario_id, first))
    assert isinstance(approved, StoredScenario)
    assert await store.update_scenario(approved)
    await store.add_scenario(replace(SECOND, session_id="session-1"))
    await send(host, TakeOwnership(take=True))
    await events_until(host, lambda event: event == ACCEPTED)
    shown = [(s.title, s.approval) for s in host.scenarios.snapshot]
    events = await received(connection)
    await host.close()

    assert shown == [(SCENARIO.title, "approved"), (SECOND.title, "draft")]
    assert changes_in(events) == list(host.scenarios.snapshot)


async def test_scenarios_that_cant_be_reread_on_taking_over_show_none_with_one_error() -> None:
    store = FakeStore()
    await store.add_scenario(replace(SCENARIO, session_id="session-1"))
    host = await read_only_host(store)
    connection = await joined(host, "viewer", read=True)
    store.scenario_read_failure = "database locked"
    await send(host, TakeOwnership(take=True))
    await events_until(host, lambda event: event == ACCEPTED)
    events = await received(connection)
    await host.close()

    message = "The scenarios couldn't be read, so none are shown: database locked"
    assert [e for e in events if isinstance(e, ErrorOccurred)] == [
        ErrorOccurred(code=INTERNAL, message=message)
    ]
    assert host.scenarios.snapshot == ()


async def test_taking_over_reads_a_scenarios_files_saved_while_read_only() -> None:
    store = FakeStore()
    first = replace(SCENARIO, session_id="session-1")
    scenario_id = await store.add_scenario(first)
    host = await read_only_host(store)
    written = ScenarioFiles({"test_login.py": "assert 'saved-marker-4e1b'\n"}, ("pytest",))
    assert await store.save_scenario_files(StoredScenario(scenario_id, first), written)
    await send(host, TakeOwnership(take=True))
    await events_until(host, lambda event: event == ACCEPTED)
    tools = host._desk.scenario_tools
    assert tools is not None
    reply = await tools.read(scenario_id)
    await host.close()

    assert reply.text.endswith("## .orbit-hidden/test_login.py\n\nassert 'saved-marker-4e1b'\n")
