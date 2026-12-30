from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenarios import StoredScenario
from orbit.protocol import (
    PLANNER,
    SCENARIO_WRITER,
    AcceptTask,
    ApproveScenarios,
    TaskSpec,
    TaskState,
)
from tests.agent_fakes import FakeStore, Ticks, host_for
from tests.attach_fakes import OPEN
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO


def list_writers(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]


async def add_line(host: WorkspaceHost, title: str, needs: tuple[str, ...]) -> int:
    line = replace(SCENARIO, session_id=OPEN, title=title, needs=needs)
    added = await host.scenarios.add(line)
    assert isinstance(added, StoredScenario)
    return added.id


async def test_a_need_accepted_off_auto_after_its_line_was_approved_queues_no_writer() -> None:
    host = host_for(store=FakeStore(), clock=Ticks(), new_id=lambda: OPEN)
    need = host._board.add_draft(TaskSpec(prompt="Add the login check\n\nDo it."), PLANNER)
    scenario_id = await add_line(host, "A late login is refused", (need,))
    connection = await joined(host, "owner", read=True)
    await say(connection, "approve", ApproveScenarios(scenario_ids=(scenario_id,)))
    await received(connection)
    assert list_writers(host) == []

    await say(connection, "accept", AcceptTask(task_id=need))
    await received(connection)
    assert list_writers(host) == []

    other_id = await add_line(host, "An unrelated line", ("99",))
    await say(connection, "approve-other", ApproveScenarios(scenario_ids=(other_id,)))
    await received(connection)
    await host.close()

    assert list_writers(host) == []
