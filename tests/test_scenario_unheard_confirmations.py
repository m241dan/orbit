import asyncio
from collections.abc import Collection

from orbit.agent.domain.scenarios import ScenarioCommand, approve_scenario
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed
from tests.agent_fakes import FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import FILES, OTHER_FILES, ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed("E   AssertionError: no", 1)
SERIES: tuple[StepOutcome, ...] = (FAILED, FAILED, StepPassed("ok"))


class HeldCommands(FakeStore):
    """A store whose reads of scenario commands wait for :attr:`gate` while it's set, setting
    :attr:`entered` once one waits."""

    def __init__(self) -> None:
        super().__init__()
        self.gate: asyncio.Event | None = None
        self.entered = asyncio.Event()

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        if self.gate is not None:
            self.entered.set()
            await asyncio.wait_for(self.gate.wait(), 5)
        return await super().read_scenario_commands(scenario_ids)


async def add_flaky[S: FakeStore](run: ScenarioSetRun[S]) -> int:
    scenario_id = await run.add()
    await run.scenarios.change(scenario_id, approve_scenario)
    run.series = {f"S{scenario_id}": list(SERIES)}
    return scenario_id


async def hold_first_step[S: FakeStore](run: ScenarioSetRun[S]) -> asyncio.Event:
    gate = asyncio.Event()
    run.gate = gate
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.ran) == 1)
    return gate


async def flake_once_more(run: ScenarioSetRun[FakeStore], ended: int) -> None:
    run.gate = None
    assert run.runs.fire("scenarios") is True
    await run.ended(ended + 2)


async def test_a_flake_after_a_confirmation_whose_commands_went_unread_isnt_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_flaky(run)
    gate = await hold_first_step(run)
    run.store.scenario_read_failure = "disk gone"
    gate.set()
    await run.ended()
    await quiet_within(1)
    run.store.scenario_read_failure = None

    await flake_once_more(run, 1)

    assert len(run.firing.given) == 3
    assert run.status(scenario_id) == "passing"
    assert run.confirmed == []


async def test_a_flake_after_a_cancelled_confirmation_isnt_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_flaky(run)
    first = await hold_first_step(run)
    run.gate = asyncio.Event()
    first.set()
    await eventually(lambda: len(run.ran) == 2)
    assert run.firing.cancel("set-scenarios") is True
    await run.ended(2)

    await flake_once_more(run, 2)

    assert len(run.firing.given) == 4
    assert run.status(scenario_id) == "passing"
    assert run.confirmed == []


async def test_a_scenario_rewritten_as_its_confirmation_fires_isnt_confirmed_by_its_new_run() -> (
    None
):
    store = HeldCommands()
    run = ScenarioSetRun(store)
    scenario_id = await add_flaky(run)
    gate = await hold_first_step(run)
    store.gate = asyncio.Event()
    gate.set()
    await asyncio.wait_for(store.entered.wait(), 5)

    await run.scenarios.save_files(scenario_id, OTHER_FILES)
    store.gate.set()
    store.gate = None
    await run.ended(3)

    assert run.commands == [FILES.command, OTHER_FILES.command, OTHER_FILES.command]
    assert run.status(scenario_id) == "passing"
    assert run.confirmed == []
