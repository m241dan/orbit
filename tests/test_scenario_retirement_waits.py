from dataclasses import replace

from orbit.agent.application.ports import StorageFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_waits import HabitatPaused
from orbit.agent.domain.roles import role_task
from orbit.agent.domain.scenario_judging import word_scenario_fix
from orbit.agent.domain.scenarios import StoredScenario
from orbit.agent.domain.storage_halt import StorageErrorKind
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
from tests.waiting import eventually

CODEC = TaskSpec(prompt="Add the protobuf codec.")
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


def hosting(prompts: list[str], store: FakeStore | None = None) -> WorkspaceHost:
    scripts = (asks_for_the_habitat(prompts), gives_up, completes(prompts))
    session, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree_tracking(*TRACKED),
        scripts=scripts,
        store=store if store is not None else FakeStore(),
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


class SecondRetirementFails(FakeStore):
    """A store whose save of the second scenario retired fails, and every other works."""

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if stored.id == 2 and stored.scenario.status == "retired":
            raise StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
        return await super().update_scenario(stored)


async def test_retiring_the_scenario_whose_fix_waits_lifts_the_pause_and_runs_the_next() -> None:
    prompts: list[str] = []
    session = hosting(prompts)
    await built(session)
    scenario_id, fix_id = await queue_scenario_fix(session)
    await send(session, AddTask(task=FLAG))
    await run_until_paused(session)

    await send(session, RetireScenarios(scenario_ids=(scenario_id,)))
    paused = turns_of(session).paused
    await eventually(lambda: len(prompts) == 2 or paused is not None)

    assert paused is None
    assert session._board.get(fix_id).status == "cancelled"
    assert prompts[1].startswith(FLAG.prompt)
    await session.close()


async def test_a_later_scenarios_save_failing_still_lifts_the_wait_the_first_ones_fix_held() -> (
    None
):
    prompts: list[str] = []
    session = hosting(prompts, SecondRetirementFails())
    await built(session)
    first_id, first_fix = await queue_scenario_fix(session)
    second_id, second_fix = await queue_scenario_fix(session)
    await send(session, AddTask(task=FLAG))
    await run_until_paused(session)

    await send(session, RetireScenarios(scenario_ids=(first_id, second_id)))

    assert turns_of(session).paused is None
    assert session._board.get(first_fix).status == "cancelled"
    assert session._board.get(second_fix).status != "cancelled"
    await session.close()


async def test_retiring_a_scenario_whose_fix_isnt_waited_on_keeps_the_run_paused() -> None:
    prompts: list[str] = []
    session = hosting(prompts)
    await built(session)
    await send(session, AddTask(task=CODEC))
    await run_until_paused(session)
    scenario_id, fix_id = await queue_scenario_fix(session)

    await send(session, RetireScenarios(scenario_ids=(scenario_id,)))

    assert session._board.get(fix_id).status == "cancelled"
    assert turns_of(session).paused == HabitatPaused(NEEDS)
    assert len(prompts) == 1
    await session.close()
