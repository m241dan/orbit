import asyncio
from dataclasses import replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_waits import HabitatPaused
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
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import SCENARIO
from tests.waiting import eventually

FLAG = TaskSpec(prompt="Add a flag.")
NEEDS = ("protoc",)


def asks_for_the_habitat(prompts: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("needs_habitat", needs=list(NEEDS), reason="It compiles .proto files.")
        return "completed"

    return script


def completes(prompts: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("complete_task", summary="done")
        return "completed"

    return script


def hosting(prompts: list[str], store: FakeStore) -> WorkspaceHost:
    scripts = (asks_for_the_habitat(prompts), gives_up, completes(prompts), completes(prompts))
    session, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree_tracking(*TRACKED),
        scripts=scripts,
        store=store,
    )
    return session


async def queue_scenario_fix(session: WorkspaceHost) -> tuple[int, str]:
    """Add a failing scenario to ``session`` and put a pending fix task for it on the board,
    returning the scenario's id and the task's."""
    failing = replace(
        SCENARIO,
        session_id=session._keeper.id,
        author=PLANNER_SCENARIO_AUTHOR,
        approval="approved",
        status="failing",
    )
    added = await session.scenarios.add(failing)
    assert isinstance(added, StoredScenario)
    fix = role_task(CODER, ROLES[CODER], word_scenario_fix(added, "It never logs in.", ()))
    return added.id, session._board.add_triggered(fix, SCENARIO_FIX_ORIGIN)


async def run_until_paused(session: WorkspaceHost) -> None:
    await send(session, RunTasks())
    await eventually(lambda: turns_of(session).paused is not None)
    await eventually(lambda: [t.status for t in builder_tasks(session)] == ["gave_up"])


class SecondRetirementGated(FakeStore):
    """A store whose save of the second scenario retired waits for ``gate``, setting ``reached``
    as it starts waiting."""

    def __init__(self) -> None:
        super().__init__()
        self.reached = asyncio.Event()
        self.gate = asyncio.Event()

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if stored.id == 2 and stored.scenario.status == "retired":
            self.reached.set()
            await self.gate.wait()
        return await super().update_scenario(stored)


async def test_retiring_two_scenarios_cancels_both_fixes_before_the_lifted_wait_reruns() -> None:
    prompts: list[str] = []
    store = SecondRetirementGated()
    session = hosting(prompts, store)
    await built(session)
    first_id, first_fix = await queue_scenario_fix(session)
    second_id, second_fix = await queue_scenario_fix(session)
    await send(session, AddTask(task=FLAG))
    await run_until_paused(session)

    retiring = asyncio.create_task(
        send(session, RetireScenarios(scenario_ids=(first_id, second_id)))
    )
    await asyncio.wait_for(store.reached.wait(), timeout=10)
    await quiet_within(2.0)
    held = (turns_of(session).paused, len(prompts))
    store.gate.set()
    await asyncio.wait_for(retiring, timeout=10)
    await eventually(lambda: len(prompts) == 2)

    assert held == (HabitatPaused(NEEDS), 1)
    assert session._board.get(first_fix).status == "cancelled"
    assert session._board.get(second_fix).status == "cancelled"
    assert turns_of(session).paused is None
    assert prompts[1].startswith(FLAG.prompt)
    await session.close()
