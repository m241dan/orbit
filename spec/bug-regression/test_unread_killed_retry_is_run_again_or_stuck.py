import asyncio

from orbit.agent.domain.autopilot import find_stuck_scenarios
from orbit.agent.domain.verification import KILL_RETRIES, StepKilled
from orbit.protocol.scenarios import STUCK_RUNS
from tests.agent_fakes import FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import MARKER, ScenarioSetRun
from tests.waiting import eventually


async def test_a_killed_runs_retry_whose_commands_cant_be_read_is_run_again_or_stuck() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add()
    run.series = {f"S{scenario_id}": [StepKilled(MARKER)] * (KILL_RETRIES + 1)}
    run.gate = asyncio.Event()

    run.runs.fire("scenarios")
    await eventually(lambda: len(run.ran) == 1)
    run.store.scenario_read_failure = "database is locked"
    run.gate.set()
    await run.ended(1)
    await quiet_within(1)
    run.store.scenario_read_failure = None
    await quiet_within(1)

    stored = run.scenarios.find(scenario_id)
    assert stored is not None
    assert stored.scenario.unrecorded is not None
    assert (
        scenario_id in run.runs.running
        or len(run.firing.fired) > 1
        or find_stuck_scenarios([stored], [], STUCK_RUNS) != ()
    ), "the killed scenario is neither run again nor stuck, so auto waits on it for ever"
