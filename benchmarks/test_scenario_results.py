import asyncio
import itertools
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import cast

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.ports import SessionStore
from orbit.agent.application.scenario_runs import ScenarioRunParts, ScenarioRuns
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetResult, SetRuns
from orbit.agent.domain.scenario_tools import MAX_LIVE_SCENARIOS
from orbit.agent.domain.scenarios import (
    WRITTEN_SCENARIO,
    LastRun,
    Scenario,
    ScenarioCommand,
    StoredScenario,
)
from orbit.agent.domain.verification import CheckSet, StepVerdict
from orbit.execution import ignore_awaited
from orbit.protocol import WRITER_SCENARIO_AUTHOR, TaskSpec, TaskState

SESSION = "s1"
LANDED = TaskState(id="1", task=TaskSpec(prompt="Do it."), status="completed", commit="abc123")
SCENARIO = Scenario(
    session_id=SESSION,
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=(LANDED.id,),
    author=WRITER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
    writing=WRITTEN_SCENARIO,
)
COMMAND = ("pytest", ".orbit-hidden/test_login.py")


class _HeldStore:
    """The scenario methods of a session store over :attr:`scenarios`, held in memory, counting
    each write of several scenarios' states in :attr:`writes`."""

    def __init__(self, scenarios: Mapping[int, Scenario]) -> None:
        self.scenarios = dict(scenarios)
        self.writes = 0

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        return tuple(
            StoredScenario(scenario_id, scenario)
            for scenario_id, scenario in self.scenarios.items()
            if scenario.session_id == session_id
        )

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        return tuple(
            ScenarioCommand(StoredScenario(scenario_id, self.scenarios[scenario_id]), COMMAND)
            for scenario_id in scenario_ids
        )

    async def update_scenarios(self, changed: Collection[StoredScenario]) -> frozenset[int]:
        self.writes += 1
        self.scenarios.update({stored.id: stored.scenario for stored in changed})
        return frozenset(stored.id for stored in changed)

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        return 0


class _HeldSets(SetRuns):
    """Set runs that hold the sets given, run none, and note each run asked for in
    :attr:`asked`."""

    def __init__(self) -> None:
        self.given: tuple[CheckSet, ...] = ()
        self.asked = asyncio.Event()

    def use_sets(self, sets: Sequence[CheckSet]) -> None:
        self.given = tuple(sets)

    def run(self, name: str, trigger: str) -> None:
        self.asked.set()

    def find_running_set(self, name: str) -> CheckSet | None:
        return None

    def find_due_set(self, name: str) -> CheckSet | None:
        return None


async def _fire(store: _HeldStore) -> tuple[ScenarioRuns, SetResult]:
    scenarios = Scenarios(cast(SessionStore, store), ignore_awaited)
    await scenarios.open(SESSION)
    sets = _HeldSets()
    seeds = itertools.count(1)
    runs = ScenarioRuns(
        ScenarioRunParts(
            scenarios,
            lambda: (LANDED,),
            lambda: sets,
            ignore_awaited,
            ignore_awaited,
            lambda: next(seeds),
            lambda: SCENARIO.at,
        )
    )
    assert runs.fire("scenarios") is True
    await asyncio.wait_for(sets.asked.wait(), 5)
    [fired] = sets.given
    passed: StepVerdict = "passed"
    verdicts = tuple((step.name, passed) for step in fired.steps)
    return runs, SetResult(fired, "c1", "scenarios", verdicts=verdicts)


def test_hearing_a_first_run_of_the_most_live_scenarios(benchmark: BenchmarkFixture) -> None:
    held = {scenario_id: SCENARIO for scenario_id in range(1, MAX_LIVE_SCENARIOS + 1)}
    loop = asyncio.new_event_loop()
    stores: list[_HeldStore] = []

    def fire() -> tuple[tuple[ScenarioRuns, SetResult], dict[str, object]]:
        store = _HeldStore(held)
        stores.append(store)
        return loop.run_until_complete(_fire(store)), {}

    def hear(runs: ScenarioRuns, result: SetResult) -> None:
        loop.run_until_complete(runs.hear(result))

    try:
        benchmark.pedantic(hear, setup=fire, rounds=20)  # type: ignore[no-untyped-call]
    finally:
        loop.close()

    store = stores[-1]
    assert store.writes == 1
    assert {scenario.status for scenario in store.scenarios.values()} == {"passing"}
