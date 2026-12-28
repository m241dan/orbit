from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenarios import Scenario, ScenarioFiles, approve_scenario
from orbit.protocol import (
    INTERNAL,
    PLANNER_SCENARIO_AUTHOR,
    ActivateSession,
    AddTask,
    Attach,
    ErrorOccurred,
    ScenarioChanged,
    Snapshot,
)
from tests.agent_fakes import WORKSPACE, FakeStore, Ticks, host_for
from tests.attach_fakes import EARLIER, OPEN, outcome, snapshot_in, stored
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import add_scenario, add_written_scenario
from tests.server_fakes import TASK
from tests.store_views import open_view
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
WRITTEN = ScenarioFiles(
    {"test_login.py": "assert 'hidden-marker-3b8f'\n"},
    ("pytest", ".orbit-hidden/test_login.py"),
)
SECOND = replace(SCENARIO, title="A fresh login is let in")
EARLIER_SCENARIO = replace(SCENARIO, session_id=EARLIER, title="An earlier login is kept")


def titles(snapshot: Snapshot) -> list[str]:
    return [shown.title for shown in snapshot.scenarios]


async def attached_snapshot(host: WorkspaceHost) -> Snapshot:
    connection = await joined(host, "viewer")
    return snapshot_in(await received(connection))


async def test_a_connection_after_two_scenarios_are_added_gets_both_in_order() -> None:
    host = host_over(FakeStore())
    await add_written_scenario(host.scenarios, SCENARIO, WRITTEN)
    await add_written_scenario(host.scenarios, SECOND, WRITTEN)
    snapshot = await attached_snapshot(host)
    await host.close()

    assert titles(snapshot) == [SCENARIO.title, SECOND.title]
    assert "hidden-marker-3b8f" not in snapshot.model_dump_json()
    assert "pytest" not in snapshot.model_dump_json()


async def test_a_scenario_added_reaches_the_workspaces_connections() -> None:
    host = host_over(FakeStore())
    connection = await joined(host, "viewer", read=True)
    added = await add_scenario(host.scenarios, SCENARIO)
    events = await received(connection)
    await host.close()

    assert [e for e in events if isinstance(e, ScenarioChanged)] == list(host.scenarios.snapshot)
    assert host.scenarios.snapshot[0].scenario_id == added.id


async def test_a_session_switch_shows_the_new_sessions_scenarios_alone() -> None:
    store = stored()
    await store.add_scenario(EARLIER_SCENARIO)
    host = host_over(store)
    await host.scenarios.add(SCENARIO)
    connection = await joined(host, "user", read=True)
    await say(connection, "add", AddTask(task=TASK))
    await received(connection)
    await say(connection, "activate", ActivateSession(session=EARLIER))
    snapshot = snapshot_in(await received(connection))
    await host.close()

    assert titles(snapshot) == [EARLIER_SCENARIO.title]


async def test_a_saved_sessions_read_only_view_shows_its_own_scenarios() -> None:
    store = stored()
    await store.add_scenario(EARLIER_SCENARIO)
    host = host_over(store)
    await host.scenarios.add(SCENARIO)
    connection = await joined(host, "viewer", read=True)
    await say(connection, "attach", Attach(workspace=WORKSPACE, session=EARLIER))
    snapshot = snapshot_in(await received(connection))
    await host.close()

    assert (snapshot.active, titles(snapshot)) == (False, [EARLIER_SCENARIO.title])


async def test_scenarios_that_cant_be_read_on_a_switch_show_none_with_an_error() -> None:
    store = stored()
    await store.add_scenario(EARLIER_SCENARIO)
    store.scenario_read_failure = "database locked"
    host = host_over(store)
    connection = await joined(host, "user", read=True)
    await say(connection, "add", AddTask(task=TASK))
    await received(connection)
    await say(connection, "activate", ActivateSession(session=EARLIER))
    events = await received(connection)
    await host.close()

    message = "The scenarios couldn't be read, so none are shown: database locked"
    assert ErrorOccurred(code=INTERNAL, message=message) in events
    assert snapshot_in(events).scenarios == ()
    assert host.saved_session.id == EARLIER
    assert outcome(events).command_id == "activate"


async def test_a_host_shows_the_scenarios_its_store_holds_for_the_session_it_opens() -> None:
    store = FakeStore()
    await store.add_scenario(SCENARIO)
    await store.add_scenario(replace(SECOND, session_id="elsewhere"))
    host = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN)
    host.start_background()
    await eventually(lambda: host.scenarios.snapshot)
    snapshot = await attached_snapshot(host)
    await host.close()

    assert titles(snapshot) == [SCENARIO.title]


async def test_a_restarted_host_shows_the_scenarios_and_states_it_kept(
    tmp_path: Path, workspace: Path
) -> None:
    state = tmp_path / "state"
    store = await open_view(state, workspace)
    first = host_for(store=store, clock=Ticks(), new_id=lambda: "session-1")
    first.saved_session.use()
    added = await add_scenario(first.scenarios, replace(SCENARIO, session_id="session-1"))
    await first.scenarios.change(added.id, approve_scenario)
    await first.close()
    await store.close()

    reopened = await open_view(state, workspace)
    second = host_for(store=reopened, clock=Ticks(), new_id=lambda: "session-2")
    await second.open_latest()
    snapshot = await attached_snapshot(second)
    await second.close()
    await reopened.close()

    assert second.saved_session.id == "session-1"
    assert [(s.title, s.approval) for s in snapshot.scenarios] == [(SCENARIO.title, "approved")]


async def test_a_restarted_hosts_read_scenario_gives_the_saved_files_and_command(
    tmp_path: Path, workspace: Path
) -> None:
    state = tmp_path / "state"
    store = await open_view(state, workspace)
    first = host_for(store=store, clock=Ticks(), new_id=lambda: "session-1")
    first.saved_session.use()
    scenario = replace(SCENARIO, session_id="session-1")
    added = await add_written_scenario(first.scenarios, scenario, WRITTEN)
    await first.close()
    await store.close()

    reopened = await open_view(state, workspace)
    second = host_for(store=reopened, clock=Ticks(), new_id=lambda: "session-2")
    await second.open_latest()
    tools = second._desk.scenario_tools
    assert tools is not None
    reply = await tools.read(added.id)
    await second.close()
    await reopened.close()

    assert not reply.is_error
    assert "Command: pytest .orbit-hidden/test_login.py" in reply.text
    assert reply.text.endswith("## .orbit-hidden/test_login.py\n\nassert 'hidden-marker-3b8f'\n")
