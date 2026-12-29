from collections.abc import Mapping
from dataclasses import replace

import pytest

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
from orbit.protocol import SCENARIO_WRITER, Event, TaskSpec, TaskState
from orbit.tracing import AttributeKey, SpanEventName
from tests.agent_fakes import ROLES, FakeStore
from tests.scenario_helpers import FILES, SCENARIO, add_written_scenario
from tests.telemetry_helpers import Traced

WRITER_DISABLED: Mapping[str, Role] = {
    **ROLES,
    SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update={"enabled": False}),
}
WRITER_MISSING: Mapping[str, Role] = {
    name: role for name, role in ROLES.items() if name != SCENARIO_WRITER
}


@pytest.mark.parametrize(
    "roles", [WRITER_DISABLED, WRITER_MISSING], ids=["writer disabled", "writer missing"]
)
async def test_a_changed_interface_with_no_writer_leaves_the_scenario_as_it_is_and_noted(
    roles: Mapping[str, Role],
) -> None:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    scenarios = Scenarios(FakeStore(), publish)
    board = TaskBoard()
    writing = ScenarioWriting(Tasks(board, publish), lambda: roles, ignore_change, tuple)
    changes = InterfaceChanges(scenarios, ScenarioRepairs(writing, publish))
    stored = await add_written_scenario(
        scenarios, replace(SCENARIO, session_id="session-1", needs=("7",)), FILES
    )
    landed = TaskState(id="7", task=TaskSpec(prompt="Do it."), status="completed")
    traced = Traced()

    with traced.telemetry.span("landing"):
        await changes.hear_landed(landed, ("login takes a token",))

    found = scenarios.find(stored.id)
    assert found is not None
    assert found.scenario.status == "waiting"
    assert board.tasks == ()
    [span] = traced.spans("landing")
    assert [event.name for event in span.events] == [SpanEventName.SCENARIO_UNREPAIRED]
    assert dict(span.events[0].attributes or {}) == {AttributeKey.SCENARIO_ID: stored.id}
