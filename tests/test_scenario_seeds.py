from dataclasses import replace

import pytest

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import HiddenFilesUnread
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.scenario_tools import word_scenario
from orbit.agent.domain.scenarios import StoredScenario, approve_scenario
from orbit.agent.domain.verification import CheckSet, StepFailed, StepPassed, VerificationStep
from orbit.protocol import TaskState
from tests.agent_fakes import (
    LINT,
    FakeStore,
    FakeTree,
    Steps,
    agent_exited,
    board,
    checking,
    claims_done,
    count_seeds,
    draw_seeds,
    events_until,
    session_for,
    settle,
    start,
)
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR
from tests.local_runtime import LocalRuntime
from tests.scenario_helpers import FILES, MARKER, SCENARIO, ScenarioSetRun, add_written_scenario

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)
HIDDEN_FOLDER_TARGET = "/.orbit-hidden"
SOAK = VerificationStep("Soak", ("soak",), "slow")
PROJECT_HIDDEN = CheckSet("slow", (SOAK,), visibility="hidden")


def seeded(seed: int) -> dict[str, str]:
    return {"ORBIT_SCENARIO_SEED": str(seed)}


def list_hidden_envs(runtime: LocalRuntime) -> list[dict[str, str]]:
    return [dict(spec.env) for _, spec in runtime.started if is_hidden_step(spec)]


def is_hidden_step(spec: ContainerSpec) -> bool:
    return any(bind.target.endswith(HIDDEN_FOLDER_TARGET) for bind in spec.binds)


async def test_two_scenario_steps_each_get_their_own_drawn_seed_and_no_other_variable() -> None:
    run = ScenarioSetRun(FakeStore())
    run.draw_seed = draw_seeds(11, 22)
    await run.add()
    await run.add()

    run.runs.fire("scenarios")
    await run.ended()

    assert list_hidden_envs(run.runtime) == [seeded(11), seeded(22)]


async def test_a_first_failures_confirmation_runs_with_the_seed_of_the_run_it_confirms() -> None:
    run = ScenarioSetRun(FakeStore())
    run.draw_seed = draw_seeds(11, 22)
    scenario_id = await run.add()
    run.series = {f"S{scenario_id}": [FAILED, StepPassed("ok")]}

    run.runs.fire("scenarios")
    await run.ended(2)

    assert list_hidden_envs(run.runtime) == [seeded(11), seeded(11)]


async def test_each_new_run_draws_a_fresh_seed() -> None:
    run = ScenarioSetRun(FakeStore())
    run.draw_seed = draw_seeds(11, 22)
    await run.add()

    run.runs.fire("scenarios")
    await run.ended()
    run.runs.fire("scenarios")
    await run.ended(2)

    assert list_hidden_envs(run.runtime) == [seeded(11), seeded(22)]


async def test_a_failure_keeps_its_seed_with_its_output_and_a_status_change_keeps_both() -> None:
    run = ScenarioSetRun(FakeStore())
    run.draw_seed = draw_seeds(11)
    scenario_id = await run.add()
    run.outcomes = {f"S{scenario_id}": FAILED}

    run.runs.fire("scenarios")
    await run.ended(2)
    failed = await run.scenarios.load(scenario_id)
    await run.scenarios.change(scenario_id, approve_scenario)
    approved = await run.scenarios.load(scenario_id)

    assert failed is not None and approved is not None
    assert (failed.last_output, failed.last_seed) == (FAILED.output, 11)
    assert "\nLast seed: 11\n" in word_scenario(failed)
    assert approved.stored.scenario.approval == "approved"
    assert (approved.last_output, approved.last_seed) == (FAILED.output, 11)


async def test_an_approved_step_that_cant_start_keeps_the_seed_it_was_given() -> None:
    run = ScenarioSetRun(FakeStore())
    run.draw_seed = draw_seeds(11)
    scenario_id = await run.add()
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {f"S{scenario_id}": StepFailed(f"no such image {MARKER}")}

    run.runs.fire("scenarios")
    await run.ended()

    loaded = await run.scenarios.load(scenario_id)
    assert loaded is not None and loaded.last_seed == 11


async def test_a_pass_clears_the_seed_a_failure_kept() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add()
    run.series = {f"S{scenario_id}": [FAILED, FAILED]}
    run.runs.fire("scenarios")
    await run.ended(2)

    run.runs.fire("scenarios")
    await run.ended(3)

    loaded = await run.scenarios.load(scenario_id)
    assert loaded is not None and (loaded.last_output, loaded.last_seed) == (None, None)
    assert "Last seed" not in word_scenario(loaded)


def test_another_sets_steps_read_no_variables() -> None:
    run = ScenarioSetRun(FakeStore())

    assert run.runs.read_hidden_variables("slow", SOAK) == {}


async def test_a_step_of_no_run_fired_reads_no_seed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add()

    with pytest.raises(HiddenFilesUnread, match=f"No scenario S{scenario_id} to run is held"):
        run.runs.read_hidden_variables("scenarios", VerificationStep(f"S{scenario_id}", ("x",)))


def hosted(steps: Steps, runtime: LocalRuntime, first_seed: int) -> WorkspaceHost:
    session, _, _ = session_for(
        claims_done,
        verification=checking((LINT,), steps),
        sets=(PROJECT_HIDDEN,),
        tree=FakeTree(),
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR, FakeSpecCopies()),
        draw_seed=count_seeds(first_seed),
    )
    return session


async def landed_task(session: WorkspaceHost) -> TaskState:
    await start(session)
    events = await settle(session)
    [state] = board(events)
    assert state.commit is not None
    return state


async def add_landed_scenario(session: WorkspaceHost, state: TaskState) -> StoredScenario:
    scenario = replace(SCENARIO, session_id=session._keeper.id, needs=(state.id,))
    return await add_written_scenario(session._scenarios, scenario, FILES)


async def test_a_hosts_scenario_runs_draw_their_seeds_from_the_hosts_seed_source() -> None:
    runtime = LocalRuntime()
    session = hosted(Steps(True, True, True), runtime, 500)
    await add_landed_scenario(session, await landed_task(session))

    for _ in range(2):
        assert session._scenario_runs.fire("scenarios") is True
        await events_until(session, agent_exited("set-scenarios"))
    await session.close()

    assert list_hidden_envs(runtime) == [seeded(500), seeded(501)]


async def test_a_projects_own_hidden_sets_steps_get_no_seed_and_no_variable() -> None:
    runtime = LocalRuntime()
    session = hosted(Steps(True, True, True), runtime, 500)
    await landed_task(session)
    sets = session._sets
    assert sets is not None

    sets.run("slow", "slow")
    await events_until(session, agent_exited("set-slow"))
    await session.close()

    assert list_hidden_envs(runtime) == [{}]
