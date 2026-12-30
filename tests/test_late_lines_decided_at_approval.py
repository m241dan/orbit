import asyncio
from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.scenario_tools import ScenarioProposal
from orbit.agent.domain.scenario_writing import is_listing_line
from orbit.agent.domain.scenarios import StoredScenario
from orbit.protocol import (
    PLANNER,
    SCENARIO_WRITER,
    AcceptTask,
    ApproveScenarios,
    Disposition,
    RunTasks,
    SetPlannerDepth,
    TaskSpec,
    TaskState,
)
from tests.agent_fakes import FakeStore, Ticks, host_for
from tests.attach_fakes import OPEN
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO


def open_host(store: FakeStore) -> WorkspaceHost:
    return host_for(store=store, clock=Ticks(), new_id=lambda: OPEN)


def list_writers(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]


async def add_draft(host: WorkspaceHost) -> int:
    added = await host.scenarios.add(replace(SCENARIO, session_id=OPEN))
    assert isinstance(added, StoredScenario)
    return added.id


async def approve(host: WorkspaceHost, scenario_id: int) -> None:
    connection = await joined(host, "owner", read=True)
    await say(connection, "approve", ApproveScenarios(scenario_ids=(scenario_id,)))
    await received(connection)


async def propose_draft(host: WorkspaceHost) -> None:
    tools = host._desk.scenario_tools
    assert tools is not None
    proposal = ScenarioProposal("A draft", "Given, When, Then.", ("1",), "the login endpoint")
    await tools.propose(proposal, SCENARIO_WRITER)


async def test_a_line_approved_before_its_need_was_queued_is_never_late() -> None:
    store = FakeStore()
    host = open_host(store)
    need = host._board.add_draft(TaskSpec(prompt="Add the login check\n\nDo it."), PLANNER)
    scenario_id = await add_draft(host)
    await approve(host, scenario_id)
    host._board.accept(need)

    await propose_draft(host)
    await host._reopen_scenarios()
    await host.close()
    reopened = open_host(store)
    await reopened.open_latest()
    await reopened.close()

    assert list_writers(host) == list_writers(reopened) == []


async def test_a_line_approved_while_its_phase_opens_is_listed_by_one_writer() -> None:
    host = open_host(FakeStore())
    connection = await joined(host, "owner", read=True)
    await say(connection, "depth", SetPlannerDepth(depth="auto"))
    await received(connection)
    need = host._board.add_draft(TaskSpec(prompt="Add the login check\n\nDo it."), PLANNER)
    scenario_id = await add_draft(host)
    accepted, gate = asyncio.Event(), asyncio.Event()
    parts = host._autopilot._parts

    async def hold_accept(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        handled = await parts.handle(command, command_id)
        accepted.set()
        await asyncio.wait_for(gate.wait(), 5)
        return handled

    host._autopilot._parts = replace(parts, handle=hold_accept)
    turn = asyncio.create_task(host._autopilot.turn_ended(EndedTurn(PLANNER, "completed", (need,))))
    await asyncio.wait_for(accepted.wait(), 5)
    await approve(host, scenario_id)
    gate.set()
    await asyncio.wait_for(turn, 5)
    await host.close()

    listing = [state for state in list_writers(host) if is_listing_line(state, scenario_id)]
    assert [state.task.prompt.split("\n")[0] for state in listing] == [
        "Write the hidden scenarios of phase 1"
    ]
