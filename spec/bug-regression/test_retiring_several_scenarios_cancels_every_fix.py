from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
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
    TurnEndReason,
)
from tests.agent_fakes import ROLES, Call, FakeStore, Script, gives_up, send, turns_of
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import TRACKED, builder_tasks, built, opening, tree_tracking
from tests.scenario_helpers import SCENARIO
from tests.waiting import eventually, pause_for

FLAG = TaskSpec(prompt="Add a flag.")
SLOW_TITLE = "Logout after midnight"


class SlowSecondSave(FakeStore):
    async def update_scenario(self, stored: StoredScenario) -> bool:
        if stored.scenario.title == SLOW_TITLE:
            await pause_for(0.5, why="a real store's save takes a while off the loop")
        return await super().update_scenario(stored)


def asks_for_the_habitat(prompts: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("needs_habitat", needs=["protoc"], reason="It compiles .proto files.")
        return "completed"

    return script


def completes(prompts: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("complete_task", summary="done")
        return "completed"

    return script


async def queue_scenario_fix(session: WorkspaceHost, title: str) -> tuple[int, str]:
    failing = replace(
        SCENARIO,
        title=title,
        session_id=session._keeper.id,
        author=PLANNER_SCENARIO_AUTHOR,
        approval="approved",
        status="failing",
    )
    added = await session.scenarios.add(failing)
    assert isinstance(added, StoredScenario)
    fix = role_task(CODER, ROLES[CODER], word_scenario_fix(added, "It never logs in.", ()))
    return added.id, session._board.add_triggered(fix, SCENARIO_FIX_ORIGIN)


async def test_retiring_two_scenarios_cancels_the_second_fix_after_the_first_lifts_the_wait() -> (
    None
):
    prompts: list[str] = []
    scripts = (asks_for_the_habitat(prompts), gives_up, completes(prompts), completes(prompts))
    session, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree_tracking(*TRACKED),
        scripts=scripts,
        store=SlowSecondSave(),
    )
    await built(session)
    first_id, first_fix = await queue_scenario_fix(session, "Login after midnight")
    second_id, second_fix = await queue_scenario_fix(session, SLOW_TITLE)
    await send(session, AddTask(task=FLAG))
    await send(session, RunTasks())
    await eventually(lambda: turns_of(session).paused is not None)
    await eventually(lambda: [t.status for t in builder_tasks(session)] == ["gave_up"])

    await send(session, RetireScenarios(scenario_ids=(first_id, second_id)))
    await eventually(lambda: len(prompts) >= 2)
    statuses = (session._board.get(first_fix).status, session._board.get(second_fix).status)
    second_prompt = prompts[1]
    await session.close()

    assert statuses == ("cancelled", "cancelled")
    assert second_prompt.startswith(FLAG.prompt)
