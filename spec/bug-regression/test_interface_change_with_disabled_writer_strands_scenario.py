import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.scenario_writing import (
    InterfaceChanges,
    ScenarioRepairs,
    ScenarioWriting,
)
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.roles import Role
from orbit.execution import ignore_change
from orbit.protocol import DISPUTED_SCENARIO, SCENARIO_WRITER, Event, Notice, TaskSpec, TaskState
from tests.agent_fakes import ROLES, FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import FILES, SCENARIO, add_written_scenario

ROLES_WITHOUT_WRITER: Mapping[str, Role] = {
    **ROLES,
    SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update={"enabled": False}),
}


async def test_an_interface_change_with_the_writer_disabled_leaves_no_scenario_stranded() -> None:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    scenarios = Scenarios(FakeStore(), publish)
    board = TaskBoard()
    writing = ScenarioWriting(
        Tasks(board, publish), lambda: ROLES_WITHOUT_WRITER, ignore_change, tuple
    )
    changes = InterfaceChanges(scenarios, ScenarioRepairs(writing, publish))
    stored = await add_written_scenario(
        scenarios, replace(SCENARIO, session_id="session-1", needs=("7",)), FILES
    )

    landed = TaskState(id="7", task=TaskSpec(prompt="Do it."), status="completed")
    await changes.hear_landed(landed, ("login takes a token",))

    found = scenarios.find(stored.id)
    assert found is not None
    writers = [state for state in board.tasks if state.task.role == SCENARIO_WRITER]
    notices = [event for event in published if isinstance(event, Notice)]
    stranded = found.scenario.status == DISPUTED_SCENARIO and not writers and not notices
    assert not stranded, "scenario left disputed with no writer queued and no notice to the owner"
