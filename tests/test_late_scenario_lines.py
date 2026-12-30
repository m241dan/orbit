from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_tools import ScenarioProposal
from orbit.agent.domain.scenarios import Scenario, StoredScenario
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    SCENARIO_WRITER,
    ApproveScenarios,
    TaskSpec,
    TaskState,
)
from tests.agent_fakes import OWNER, ROLES, FakeLock, FakeStore, Ticks, host_for
from tests.attach_fakes import EARLIER, OPEN, WHEN
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO
from tests.server_fakes import TASK
from tests.waiting import eventually

NEED = TaskState(id="1", task=TASK, status="completed")


def open_host(store: FakeStore, roles: dict[str, Role] = ROLES) -> WorkspaceHost:
    return host_for(store=store, clock=Ticks(), new_id=lambda: OPEN, roles=roles)


def list_writers(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]


def without_writer() -> dict[str, Role]:
    return {**ROLES, SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update={"enabled": False})}


async def add_running_need(host: WorkspaceHost) -> None:
    task_id = host._board.add(TaskSpec(prompt="Add the login check"))
    host._board.set_status(task_id, "running", WHEN)


async def approve(host: WorkspaceHost, scenario_id: int) -> None:
    connection = await joined(host, "owner", read=True)
    await say(connection, "approve", ApproveScenarios(scenario_ids=(scenario_id,)))
    await received(connection)


async def add_draft(host: WorkspaceHost) -> int:
    added = await host.scenarios.add(replace(SCENARIO, session_id=OPEN))
    assert isinstance(added, StoredScenario)
    return added.id


async def test_approving_a_line_whose_need_is_running_queues_one_writer_naming_it() -> None:
    host = open_host(FakeStore())
    await add_running_need(host)
    scenario_id = await add_draft(host)

    await approve(host, scenario_id)
    await approve(host, scenario_id)
    await host.scenarios.add(replace(SCENARIO, session_id=OPEN, title="Another"))
    await host.close()

    [writer] = list_writers(host)
    assert writer.task.prompt.startswith("Write hidden scenarios S1\n")
    assert "- S1: A late login is refused:" in writer.task.prompt


async def test_approving_a_late_line_with_the_writer_disabled_queues_nothing() -> None:
    host = open_host(FakeStore(), without_writer())
    await add_running_need(host)
    scenario_id = await add_draft(host)

    await approve(host, scenario_id)
    await host.close()

    assert list_writers(host) == []


async def test_a_proposal_queues_the_writer_of_a_line_found_late_before() -> None:
    host = open_host(FakeStore())
    await add_running_need(host)
    await host.scenarios.add(
        replace(SCENARIO, session_id=OPEN, approval="approved", listing="late")
    )
    assert list_writers(host) == []

    await propose_draft(host)
    await host.close()

    [writer] = list_writers(host)
    assert writer.task.prompt.startswith("Write hidden scenarios S1\n")


async def propose_draft(host: WorkspaceHost) -> None:
    tools = host._desk.scenario_tools
    assert tools is not None
    proposal = ScenarioProposal("A draft", "Given, When, Then.", ("1",), "the login endpoint")
    await tools.propose(proposal, SCENARIO_WRITER)


def holding_late_line() -> FakeStore:
    store = FakeStore()
    record = SessionRecord(
        id=EARLIER, name="old work", created=WHEN, last_active=WHEN, tasks=(NEED,), last_task=1
    )
    store.saved.append(record)
    return store


async def add_late_line(store: FakeStore) -> None:
    scenario: Scenario = replace(SCENARIO, session_id=EARLIER, approval="approved", listing="late")
    await store.add_scenario(scenario)


async def test_a_host_opened_over_a_late_line_queues_one_writer_and_reopening_none() -> None:
    store = holding_late_line()
    await add_late_line(store)
    first = open_host(store)
    await first.open_latest()
    await first.close()
    second = host_for(store=store, clock=Ticks(), new_id=lambda: "session-2")
    await second.open_latest()
    await second.close()

    assert first.saved_session.id == second.saved_session.id == EARLIER
    [writer] = list_writers(second)
    assert writer.task.prompt.startswith("Write hidden scenarios S1\n")
    assert "- 1: " in writer.task.prompt


async def test_a_host_opened_over_a_late_line_with_the_writer_disabled_queues_nothing() -> None:
    store = holding_late_line()
    await add_late_line(store)
    host = open_host(store, without_writer())
    await host.open_latest()
    await host.close()

    assert list_writers(host) == []


async def test_a_started_host_rereading_a_late_line_of_its_open_session_queues_its_writer() -> None:
    store = FakeStore()
    await store.add_scenario(
        replace(SCENARIO, session_id=OPEN, approval="approved", listing="late")
    )
    host = open_host(store)
    await add_running_need(host)

    host.start_background()
    await eventually(lambda: list_writers(host))
    await host.close()

    [writer] = list_writers(host)
    assert writer.task.prompt.startswith("Write hidden scenarios S1\n")


async def test_a_read_only_host_opened_over_a_late_line_queues_nothing() -> None:
    store = holding_late_line()
    await add_late_line(store)
    host = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN, owner=OWNER, lock=FakeLock())
    await host.open_latest()
    await host.close()

    assert host.saved_session.id == EARLIER
    assert list_writers(host) == []


async def test_a_closed_host_hearing_a_proposal_queues_no_late_writer() -> None:
    host = open_host(FakeStore())
    await add_running_need(host)
    await host.scenarios.add(
        replace(SCENARIO, session_id=OPEN, approval="approved", listing="late")
    )
    await host.close()

    await propose_draft(host)

    assert list_writers(host) == []
