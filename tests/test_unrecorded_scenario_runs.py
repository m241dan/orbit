from dataclasses import replace
from datetime import timedelta

from orbit.agent.domain.autopilot import find_stuck_scenarios
from orbit.agent.domain.scenarios import StoredScenario, UnrecordedRuns, approve_scenario
from orbit.agent.domain.verification import KILL_RETRIES, StepFailed, StepKilled, StepOutcome
from orbit.protocol import (
    CODER,
    SCENARIO_FIX_ORIGIN,
    TaskSpec,
    TaskState,
    UnrecordedRunsState,
)
from orbit.protocol.scenarios import STUCK_RUNS
from tests.agent_fakes import FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun
from tests.task_clocks import NOW

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)


def kill_every_try() -> list[StepOutcome]:
    return [StepKilled(MARKER)] * (KILL_RETRIES + 1)


async def add_approved(run: ScenarioSetRun[FakeStore]) -> StoredScenario:
    scenario_id = await run.add(SCENARIO)
    approved = await run.scenarios.change(scenario_id, approve_scenario)
    assert isinstance(approved, StoredScenario)
    return approved


def counts(run: ScenarioSetRun[FakeStore], scenario_id: int) -> list[UnrecordedRunsState | None]:
    return [change.unrecorded for change in run.changes() if change.scenario_id == scenario_id]


async def test_a_first_failure_counts_one_unconfirmed_and_its_confirmed_failure_clears_it() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = (await add_approved(run)).id
    run.outcomes = {f"S{scenario_id}": FAILED}

    run.runs.fire("scenarios")
    await run.ended(2)
    await quiet_within(1)

    unconfirmed = UnrecordedRunsState(count=1, since=NOW, reason="unconfirmed")
    assert counts(run, scenario_id)[-2:] == [unconfirmed, None]
    assert run.status(scenario_id) == "failing"
    assert run.counted(scenario_id) is None


async def test_a_failure_whose_confirmations_are_killed_counts_up_to_stuck_runs_and_stops() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = (await add_approved(run)).id
    run.series = {f"S{scenario_id}": [FAILED, *kill_every_try(), *kill_every_try()]}
    run.tick = timedelta(minutes=1)

    run.runs.fire("scenarios")
    await run.ended(STUCK_RUNS)
    await quiet_within(1)

    assert len(run.firing.given) == STUCK_RUNS
    assert [result.verdicts for result in run.results] == [
        ((f"S{scenario_id}", "failed"),),
        ((f"S{scenario_id}", "killed"),),
        ((f"S{scenario_id}", "killed"),),
    ]
    [*_, last] = counts(run, scenario_id)
    assert last == UnrecordedRunsState(count=STUCK_RUNS, since=NOW, reason="killed")
    stored = run.scenarios.find(scenario_id)
    assert stored is not None
    assert find_stuck_scenarios([stored], [], 3) == (
        (scenario_id, "gave no result in its last 3 runs"),
    )


def test_a_scenario_stuck_on_its_runs_isnt_stuck_while_its_fix_is_pending() -> None:
    counted = UnrecordedRuns(STUCK_RUNS, NOW, "killed")
    stored = StoredScenario(1, replace(SCENARIO, writing="written", unrecorded=counted))
    fix = TaskState(
        id="9",
        task=TaskSpec(prompt="Make S1's behaviour hold: A", role=CODER),
        status="pending",
        origin=SCENARIO_FIX_ORIGIN,
    )
    assert find_stuck_scenarios([stored], [fix], 3) == ()
    assert find_stuck_scenarios([stored], [], 3) == ((1, "gave no result in its last 3 runs"),)


async def test_a_killed_confirmation_runs_again_as_that_confirmation_at_its_seed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = (await add_approved(run)).id
    run.series = {f"S{scenario_id}": [FAILED, *kill_every_try(), FAILED]}

    run.runs.fire("scenarios")
    await run.ended(3)
    await quiet_within(1)

    assert run.status(scenario_id) == "failing"
    assert run.counted(scenario_id) is None
    assert run.confirmed == [(scenario_id,)]
    assert len(run.results) == 3


async def test_a_killed_run_below_stuck_runs_runs_again_in_a_fire_of_its_own() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add()
    run.series = {f"S{scenario_id}": kill_every_try()}

    run.runs.fire("scenarios")
    await run.ended(2)
    await quiet_within(1)

    assert run.firing.list_given_steps() == [[f"S{scenario_id}"], [f"S{scenario_id}"]]
    assert (run.status(scenario_id), run.counted(scenario_id)) == ("passing", None)


async def test_a_confirmation_and_a_killed_runs_retry_go_in_one_fire() -> None:
    run = ScenarioSetRun(FakeStore())
    failing, killed = (await add_approved(run)).id, (await add_approved(run)).id
    run.series = {f"S{failing}": [FAILED], f"S{killed}": kill_every_try()}

    run.runs.fire("scenarios")
    await run.ended(2)
    await quiet_within(1)

    assert run.firing.list_given_steps() == [
        [f"S{failing}", f"S{killed}"],
        [f"S{failing}", f"S{killed}"],
    ]
    assert (run.status(failing), run.status(killed)) == ("passing", "passing")
