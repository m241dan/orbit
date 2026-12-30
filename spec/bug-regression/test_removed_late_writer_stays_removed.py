from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenario_tools import ScenarioProposal
from orbit.agent.domain.scenarios import StoredScenario
from orbit.protocol import SCENARIO_WRITER, ApproveScenarios, RemoveTask, TaskSpec, TaskState
from tests.agent_fakes import FakeStore, Ticks, host_for
from tests.attach_fakes import OPEN, WHEN
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO


def list_writers(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]


async def test_a_late_writers_task_the_owner_removed_is_not_queued_again() -> None:
    host = host_for(store=FakeStore(), clock=Ticks(), new_id=lambda: OPEN)
    need_id = host._board.add(TaskSpec(prompt="Add the login check"))
    host._board.set_status(need_id, "running", WHEN)
    added = await host.scenarios.add(replace(SCENARIO, session_id=OPEN))
    assert isinstance(added, StoredScenario)
    owner = await joined(host, "owner", read=True)
    await say(owner, "approve", ApproveScenarios(scenario_ids=(added.id,)))
    await received(owner)
    [writer] = list_writers(host)

    await say(owner, "remove", RemoveTask(task_id=writer.id))
    await received(owner)
    assert list_writers(host) == []
    tools = host._desk.scenario_tools
    assert tools is not None
    proposal = ScenarioProposal("A draft", "Given, When, Then.", (need_id,), "the login endpoint")
    await tools.propose(proposal, SCENARIO_WRITER)
    await host.close()

    assert list_writers(host) == []
