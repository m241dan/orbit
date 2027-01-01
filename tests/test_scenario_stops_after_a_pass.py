import asyncio
from collections.abc import Mapping
from dataclasses import replace

from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import (
    LastRun,
    ScenarioFiles,
    ScenarioVerdict,
    StoredScenario,
    approve_scenario,
    record_scenario_run,
    wait_scenario,
)
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, CODER, Notice, ScenarioVerdictState, TaskState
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
    """A store whose saves of a scenario with a verdict and no stop wait for :attr:`gate`, open
    at first, holding the scenarios' changes; :attr:`reached` is set once one waits."""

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


class GatedOutputsStore(FakeStore):
    """A store whose saving of outputs waits for :attr:`gate`, open at first, holding the
    scenarios' changes."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.gate.set()

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        await self.gate.wait()
        return await super().save_scenario_outputs(outputs)


def without_coder() -> dict[str, Role]:
    return {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}


def record_pass(stored: StoredScenario) -> StoredScenario:
    return record_scenario_run(stored, "passed")


async def failing[S: FakeStore](run: ScenarioSetRun[S]) -> None:
    scenario_id = await run.add(replace(SCENARIO, write_attempts=0), WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    await fail_confirmed(run, 2)


async def fail_confirmed[S: FakeStore](run: ScenarioSetRun[S], runs: int) -> None:
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(runs)


async def pass_as_the_verdict_saves(run: ScenarioSetRun[GatedVerdictStore]) -> None:
    store = run.store
    store.gate.clear()
    judging = asyncio.create_task(run.judging.judge(ScenarioJudgement(1, "code", WORDS)))
    await asyncio.wait_for(store.reached.wait(), 5)
    passing = asyncio.create_task(run.scenarios.change(1, record_pass))
    await quiet_within(1)
    store.gate.set()
    await passing
    await judging


def kept[S: FakeStore](run: ScenarioSetRun[S]) -> tuple[ScenarioVerdict | None, str | None]:
    stored = run.scenarios.find(1)
    assert stored is not None
    return stored.scenario.verdict, stored.scenario.stopped


def sent[S: FakeStore](
    run: ScenarioSetRun[S],
) -> tuple[ScenarioVerdictState | None, str | None]:
    last = run.changes()[-1]
    return last.verdict, last.stopped


def count_told[S: FakeStore](run: ScenarioSetRun[S], opening: str) -> int:
    messages = (event.message for event in run.events if isinstance(event, Notice))
    return sum(1 for message in messages if message.startswith(opening))


def arbiters[S: FakeStore](run: ScenarioSetRun[S]) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == ARBITER]


def finish_all[S: FakeStore](run: ScenarioSetRun[S]) -> None:
    for state in run.board.tasks:
        if state.status == "pending":
            run.board.finish(state.id, "completed", SCENARIO.at)


async def test_a_pass_as_the_fixes_cap_saves_its_verdict_leaves_no_stop_and_tells_nothing() -> None:
    run = ScenarioSetRun(GatedVerdictStore())
    run.fallback_fixes = 0
    await failing(run)

    await pass_as_the_verdict_saves(run)

    assert kept(run) == (None, None)
    assert sent(run) == (None, None)
    assert count_told(run, "S1 still fails after 0 fixes") == 0


async def test_a_pass_as_no_coders_verdict_saves_leaves_no_stop_and_tells_nothing() -> None:
    run = ScenarioSetRun(GatedVerdictStore())
    run.roles = without_coder()
    await failing(run)

    await pass_as_the_verdict_saves(run)

    assert kept(run) == (None, None)
    assert sent(run) == (None, None)
    assert count_told(run, "S1 still fails, and no coder is enabled to fix it") == 0


async def test_a_pass_as_the_arbiters_cap_is_saved_leaves_no_stop_and_tells_nothing() -> None:
    store = GatedOutputsStore()
    run = ScenarioSetRun(store)
    run.fallback_fixes = 0
    await failing(run)
    finish_all(run)
    await run.scenarios.change(1, wait_scenario)
    await fail_confirmed(run, 4)
    finish_all(run)
    store.gate.clear()
    held_outputs = asyncio.create_task(run.scenarios.save_outputs({1: None}))
    passing = asyncio.create_task(run.scenarios.change(1, record_pass))
    await quiet_within(1)
    held = run.scenarios.find(1)
    assert held is not None

    capping = asyncio.create_task(run.judging.queue_arbiter(held))
    await quiet_within(1)
    store.gate.set()
    await held_outputs
    await passing
    await capping

    assert len(arbiters(run)) == 2
    assert kept(run) == (None, None)
    assert sent(run) == (None, None)
    assert count_told(run, "S1 still fails after 2 arbiters") == 0
