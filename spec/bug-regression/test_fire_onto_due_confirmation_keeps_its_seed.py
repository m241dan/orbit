import asyncio
import sys
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.verification import StepFailed, StepPassed
from tests.agent_fakes import FakeStore, draw_seeds
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import MARKER, RecordingSetRuns, ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)
HIDDEN_FOLDER_TARGET = "/.orbit-hidden"


def halt_sets(run: ScenarioSetRun[FakeStore], halted: list[bool]) -> RecordingSetRuns:
    site = replace(run.firing._site, halted=lambda: halted[0])
    sets = RecordingSetRuns(site, SetTracing(run.traced.telemetry, "ws"))
    run.firing = sets
    run.sets = sets
    return sets


def is_hidden_step(spec: ContainerSpec) -> bool:
    return any(bind.target.endswith(HIDDEN_FOLDER_TARGET) for bind in spec.binds)


def list_seeds(run: ScenarioSetRun[FakeStore]) -> list[str | None]:
    return [
        dict(spec.env).get("ORBIT_SCENARIO_SEED")
        for _, spec in run.runtime.started
        if is_hidden_step(spec)
    ]


async def test_a_fire_taking_on_a_due_confirmation_keeps_the_seed_it_confirms() -> None:
    run = ScenarioSetRun(FakeStore())
    halted = [False]
    sets = halt_sets(run, halted)
    run.draw_seed = draw_seeds(11, 22, 33, 44)
    scenario_id = await run.add()
    run.series = {f"S{scenario_id}": [FAILED, StepPassed("ok")]}
    run.gate = asyncio.Event()
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: run.ran == [f"S{scenario_id}"])

    halted[0] = True
    run.gate.set()
    await run.ended(1)
    await run.fired(2)
    assert run.runs.fire("landing") is True
    await run.fired(3)
    halted[0] = False
    sets.restart()
    with suppress(TimeoutError):
        await eventually(lambda: len(list_seeds(run)) >= 2, timeout=5)

    assert list_seeds(run)[:2] == ["11", "11"]
