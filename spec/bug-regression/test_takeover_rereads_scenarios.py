import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenarios import PLANNER_AUTHOR, Scenario, StoredScenario, approve_scenario
from orbit.protocol import Event, OwnershipOffered, TakeOwnership
from tests.agent_fakes import (
    ACCEPTED,
    OWNER,
    FakeLock,
    FakeStore,
    FakeTree,
    events_until,
    send,
    session_for,
)
from tests.conftest import (  # noqa: F401
    offline_usage,
    orbit_directories,
    stand_in_bin,
    stand_in_claude,
    tmp_path,
)
from tests.waiting import eventually

SCENARIO = Scenario(
    session_id="session-1",
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("3",),
    author=PLANNER_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
    files={".orbit-hidden/test_login.py": "assert True\n"},
    command=("pytest", ".orbit-hidden/test_login.py"),
)


def offered(event: Event) -> bool:
    return isinstance(event, OwnershipOffered)


async def test_taking_over_shows_the_scenario_states_the_owner_left() -> None:
    store = FakeStore()
    scenario_id = await store.add_scenario(SCENARIO)
    lock = FakeLock(free=True)
    session, _, _ = session_for(owner=OWNER, lock=lock, tree=FakeTree(), store=store)
    await events_until(session, offered)
    await eventually(lambda: session.scenarios.snapshot, poll=0)
    approved = approve_scenario(StoredScenario(scenario_id, SCENARIO))
    assert isinstance(approved, StoredScenario)
    assert await store.update_scenario(approved)
    await send(session, TakeOwnership(take=True))
    await events_until(session, lambda event: event == ACCEPTED)
    approvals = [shown.approval for shown in session.scenarios.snapshot]
    await session.close()

    assert approvals == ["approved"]
