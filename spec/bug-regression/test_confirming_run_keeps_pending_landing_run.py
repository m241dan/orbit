import asyncio
import sys
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.verification import StepFailed
from tests.agent_fakes import FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import MARKER, RecordingSetRuns, ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)


def halt_sets(run: ScenarioSetRun[FakeStore], halted: list[bool]) -> RecordingSetRuns:
    site = replace(run.firing._site, halted=lambda: halted[0])
    sets = RecordingSetRuns(site, SetTracing(run.traced.telemetry, "ws"))
    run.firing = sets
    run.sets = sets
    return sets


async def test_a_confirming_run_keeps_the_scenarios_of_a_landing_run_still_due() -> None:
    run = ScenarioSetRun(FakeStore())
    halted = [False]
    sets = halt_sets(run, halted)
    first = await run.add()
    run.series = {f"S{first}": [FAILED]}
    run.gate = asyncio.Event()
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: run.ran == [f"S{first}"])

    landed = await run.add()
    assert run.runs.fire("landing") is True
    await run.fired(2)
    halted[0] = True
    run.gate.set()
    await run.ended(1)
    await run.fired(3)
    halted[0] = False
    sets.restart()
    await run.ended(2)
    with suppress(TimeoutError):
        await eventually(lambda: f"S{landed}" in run.ran, timeout=2)

    assert f"S{landed}" in run.ran
