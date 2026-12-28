import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenarios import PLANNER_AUTHOR, Scenario, StoredScenario
from orbit.protocol import Event, ScenarioChanged, Snapshot
from tests.agent_fakes import FakeStore, Ticks, host_for
from tests.conftest import (  # noqa: F401
    offline_usage,
    orbit_directories,
    stand_in_bin,
    stand_in_claude,
    tmp_path,
)
from tests.connection_helpers import joined, received
from tests.waiting import eventually

OPEN = "session-open"

SCENARIO = Scenario(
    session_id=OPEN,
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("3",),
    author=PLANNER_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
    files={".orbit-hidden/test_login.py": "assert True\n"},
    command=("pytest", ".orbit-hidden/test_login.py"),
)


class GatedStore(FakeStore):
    def __init__(self) -> None:
        super().__init__()
        self.listing = asyncio.Event()
        self.gate = asyncio.Event()

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        self.listing.set()
        await asyncio.wait_for(self.gate.wait(), 5)
        return await super().list_scenarios(session_id)


def shown_titles(events: list[Event]) -> set[str]:
    snapshotted = {shown.title for e in events if isinstance(e, Snapshot) for shown in e.scenarios}
    changed = {e.title for e in events if isinstance(e, ScenarioChanged)}
    return snapshotted | changed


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

    assert any(isinstance(e, Snapshot) for e in before)
    assert shown_titles(before + after) == {SCENARIO.title}
