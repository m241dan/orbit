import asyncio
from dataclasses import replace

from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import (
    ScenarioFiles,
    StoredScenario,
    approve_scenario,
    record_scenario_run,
)
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import CODER
from tests.agent_fakes import ROLES, FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

WRITTEN = ScenarioFiles(
    {"test_login.py": f"def test_login():\n    assert login(expired) == '{MARKER}'\n"},
    ("pytest",),
)
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
WORDS = "An expired token's login is let in; the login should be refused."


class GatedVerdictStore(FakeStore):
    """A store whose first save of a scenario with a verdict and no stop waits for
    :attr:`gate`, holding the scenarios' lock."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.gate.set()
        self.reached = asyncio.Event()

    async def update_scenario(self, stored: StoredScenario) -> bool:
        scenario = stored.scenario
        if scenario.verdict is not None and scenario.stopped is None and not self.gate.is_set():
            self.reached.set()
            await self.gate.wait()
        return await super().update_scenario(stored)


def without_coder() -> dict[str, Role]:
    return {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}


async def test_a_pass_recorded_while_the_verdict_saves_leaves_no_stop_on_the_passing_scenario() -> (
    None
):
    store = GatedVerdictStore()
    run = ScenarioSetRun(store)
    run.roles = without_coder()
    scenario_id = await run.add(replace(SCENARIO, write_attempts=0), WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)
    store.gate.clear()

    judging = asyncio.create_task(run.judging.judge(ScenarioJudgement(1, "code", WORDS)))
    await asyncio.wait_for(store.reached.wait(), 5)
    passing = asyncio.create_task(
        run.scenarios.change(1, lambda stored: record_scenario_run(stored, "passed"))
    )
    await quiet_within(1)
    store.gate.set()
    await passing
    await judging

    held = run.scenarios.find(1)
    assert held is not None
    assert held.scenario.verdict is None
    assert held.scenario.stopped is None
