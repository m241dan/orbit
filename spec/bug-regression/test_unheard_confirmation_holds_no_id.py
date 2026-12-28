import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenarios import approve_scenario
from orbit.agent.domain.verification import StepFailed, StepPassed
from tests.agent_fakes import FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed("E   AssertionError: no", 1)


async def test_a_flake_after_a_confirmation_that_never_started_isnt_taken_as_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add()
    await run.scenarios.change(scenario_id, approve_scenario)
    run.series = {f"S{scenario_id}": [FAILED, FAILED, StepPassed("ok")]}
    run.gate = asyncio.Event()
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.ran) == 1)
    run.sets = None
    run.gate.set()
    await run.ended(1)
    await quiet_within(1)
    run.sets = run.firing
    run.gate = None

    assert run.runs.fire("scenarios") is True
    await run.ended(2)
    await eventually(lambda: run.confirmed or len(run.firing.fired) == 3)

    assert run.confirmed == []
    assert run.status(scenario_id) != "failing"
