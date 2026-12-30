from dataclasses import replace

from orbit.agent.domain.roles import role_task
from orbit.agent.domain.scenario_judging import word_scenario_fix
from orbit.agent.domain.scenarios import StoredScenario
from orbit.protocol import (
    CODER,
    PLANNER_SCENARIO_AUTHOR,
    SCENARIO_FIX_ORIGIN,
    AddTask,
    RetireScenarios,
    RunTasks,
    TaskSpec,
)
from tests.agent_fakes import ROLES, gives_up, send, turns_of
from tests.habitat_hosts import builder_tasks, built
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.test_habitat_needs import asks, completes, hosting
from tests.waiting import eventually

FLAG = TaskSpec(prompt="Add a flag.")


async def test_retiring_a_scenario_drops_the_habitat_wait_of_its_cancelled_fix() -> None:
    prompts: list[str] = []
    rig = hosting(asks(prompts), gives_up, completes(prompts))
    rig.prompts = prompts
    session = rig.session
    await built(session)
    added = await session.scenarios.add(
        replace(
            LATE_LOGIN,
            session_id=session._keeper.id,
            author=PLANNER_SCENARIO_AUTHOR,
            approval="approved",
            status="failing",
        )
    )
    assert isinstance(added, StoredScenario)
    fix = role_task(CODER, ROLES[CODER], word_scenario_fix(added, "It never logs in.", ()))
    fix_id = session._board.add_triggered(fix, SCENARIO_FIX_ORIGIN)
    await send(session, AddTask(task=FLAG))
    await send(session, RunTasks())
    await eventually(lambda: turns_of(session).paused is not None)
    await eventually(lambda: [t.status for t in builder_tasks(session)] == ["gave_up"])
    assert rig.status(fix_id) == "pending"

    await send(session, RetireScenarios(scenario_ids=(added.id,)))
    cancelled = rig.status(fix_id)
    paused = turns_of(session).paused
    await session.close()

    assert cancelled == "cancelled"
    assert paused is None
