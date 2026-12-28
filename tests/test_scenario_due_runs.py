import asyncio
from dataclasses import replace

from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.scenarios import approve_scenario
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import StepFailed
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import MARKER, RecordingSetRuns, ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)


class Ending:
    """Whether the session is ``halted``, and the gate each run heard waits for, if set, before
    it ends."""

    def __init__(self) -> None:
        self.halted = False
        self.gate: asyncio.Event | None = None

    async def finish(self, outcome: SetOutcome) -> bool:
        if self.gate is not None:
            await asyncio.wait_for(self.gate.wait(), 5)
        return False


def start_run(ending: Ending) -> ScenarioSetRun[FakeStore]:
    run = ScenarioSetRun(FakeStore())
    site = replace(run.firing._site, halted=lambda: ending.halted, finished=ending.finish)
    sets = RecordingSetRuns(site, SetTracing(run.traced.telemetry, "ws"))
    run.firing = sets
    run.sets = sets
    return run


async def add_approved(run: ScenarioSetRun[FakeStore]) -> int:
    scenario_id = await run.add()
    await run.scenarios.change(scenario_id, approve_scenario)
    return scenario_id


async def hold_while_a_landing_run_is_due(run: ScenarioSetRun[FakeStore]) -> tuple[int, int]:
    failing = await add_approved(run)
    run.series = {f"S{failing}": [FAILED, FAILED]}
    run.gate = asyncio.Event()
    run.runs.fire("scenarios")
    await eventually(lambda: run.ran == [f"S{failing}"])
    landed = await add_approved(run)
    run.runs.fire("landing")
    await run.fired(2)
    return failing, landed


def release(run: ScenarioSetRun[FakeStore]) -> None:
    assert run.gate is not None
    run.gate.set()


def assert_both_ran_with_the_failure_confirmed(
    run: ScenarioSetRun[FakeStore], failing: int, landed: int
) -> None:
    assert run.firing.list_given_steps()[-1] == [f"S{failing}", f"S{landed}"]
    assert run.results[1].verdicts == ((f"S{failing}", "failed"), (f"S{landed}", "passed"))
    assert run.confirmed == [(failing,)]


async def test_a_confirming_run_fired_while_the_run_heard_goes_on_keeps_the_landing_run_due() -> (
    None
):
    ending = Ending()
    ending.gate = asyncio.Event()
    run = start_run(ending)

    failing, landed = await hold_while_a_landing_run_is_due(run)
    release(run)
    await run.fired(3)
    ending.gate.set()
    await run.ended(2)

    assert_both_ran_with_the_failure_confirmed(run, failing, landed)


async def test_a_confirming_run_fired_while_halted_keeps_the_landing_run_due() -> None:
    ending = Ending()
    run = start_run(ending)

    failing, landed = await hold_while_a_landing_run_is_due(run)
    ending.halted = True
    release(run)
    await run.ended(1)
    await run.fired(3)
    ending.halted = False
    run.firing.restart()
    await run.ended(2)

    assert_both_ran_with_the_failure_confirmed(run, failing, landed)
