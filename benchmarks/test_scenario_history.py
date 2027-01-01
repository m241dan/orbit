import asyncio
import itertools
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.ports import SessionStore
from orbit.agent.application.scenario_runs import ScenarioRunParts, ScenarioRuns
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetResult, SetRuns
from orbit.agent.domain.scenario_history import MAX_SCENARIO_STEPS, ScenarioStep, build_step
from orbit.agent.domain.scenario_tools import MAX_LIVE_SCENARIOS
from orbit.agent.domain.scenarios import (
    WRITTEN_SCENARIO,
    LastRun,
    Scenario,
    ScenarioCommand,
    StoredScenario,
)
from orbit.agent.domain.verification import CheckSet, StepVerdict
from orbit.agent.external import sqlite_scenarios
from orbit.agent.external.sqlite_schema import open_database
from orbit.execution import ignore_awaited
from orbit.protocol import WRITER_SCENARIO_AUTHOR, TaskSpec, TaskState

WORKSPACE = "w1"
SESSION = "s1"
LANDED = TaskState(id="1", task=TaskSpec(prompt="Do it."), status="completed", commit="abc123")
AT = datetime(2026, 12, 27, 9, 30, tzinfo=UTC)
SCENARIO = Scenario(
    session_id=SESSION,
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=(LANDED.id,),
    author=WRITER_SCENARIO_AUTHOR,
    at=AT,
    writing=WRITTEN_SCENARIO,
)
COMMAND = ("pytest", ".orbit-hidden/test_login.py")
FULL_HISTORY = tuple(
    build_step(AT + timedelta(seconds=n), "edited") for n in range(MAX_SCENARIO_STEPS)
)


class _HistoryStore:
    """The scenario methods of a session store over the database ``connection`` holds, counting
    each write of several scenarios' states in :attr:`writes`."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.writes = 0

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        return sqlite_scenarios.list_session(self.connection, WORKSPACE, session_id)

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        return sqlite_scenarios.read_commands(self.connection, WORKSPACE, scenario_ids)

    async def update_scenarios(self, changed: Collection[StoredScenario]) -> frozenset[int]:
        self.writes += 1
        return sqlite_scenarios.update_many(self.connection, WORKSPACE, changed)

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        return 0

    def list_steps(self, scenario_id: int) -> tuple[ScenarioStep, ...]:
        return sqlite_scenarios.list_steps(self.connection, WORKSPACE, SESSION, scenario_id)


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


def _fill(database: Path) -> sqlite3.Connection:
    """A database at ``database`` with the most live scenarios, each with a full history."""
    connection = open_database(database)
    connection.execute(
        "INSERT INTO workspaces (id, path, name) VALUES (?, ?, ?)",
        (WORKSPACE, str(database.parent), "project"),
    )
    for _ in range(MAX_LIVE_SCENARIOS):
        scenario_id = sqlite_scenarios.add(connection, WORKSPACE, SCENARIO, ())
        sqlite_scenarios.add_steps(connection, WORKSPACE, scenario_id, FULL_HISTORY)
    return connection


async def _fire(store: _HistoryStore) -> tuple[ScenarioRuns, SetResult]:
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
            lambda: AT + timedelta(days=1),
        )
    )
    assert runs.fire("scenarios") is True
    await asyncio.wait_for(sets.asked.wait(), 5)
    [fired] = sets.given
    passed: StepVerdict = "passed"
    verdicts = tuple((step.name, passed) for step in fired.steps)
    return runs, SetResult(fired, "c1", "scenarios", verdicts=verdicts)


def test_recording_a_run_of_the_most_live_scenarios_each_with_a_full_history(
    benchmark: BenchmarkFixture, tmp_path: Path
) -> None:
    loop = asyncio.new_event_loop()
    stores: list[_HistoryStore] = []
    rounds = itertools.count()

    def fire() -> tuple[tuple[ScenarioRuns, SetResult], dict[str, object]]:
        store = _HistoryStore(_fill(tmp_path / f"round-{next(rounds)}.db"))
        stores.append(store)
        return loop.run_until_complete(_fire(store)), {}

    def hear(runs: ScenarioRuns, result: SetResult) -> None:
        loop.run_until_complete(runs.hear(result))

    try:
        benchmark.pedantic(hear, setup=fire, rounds=5)  # type: ignore[no-untyped-call]
        store = stores[-1]
        writes = store.writes
        histories = [
            store.list_steps(scenario_id) for scenario_id in range(1, MAX_LIVE_SCENARIOS + 1)
        ]
    finally:
        loop.close()
        for held in stores:
            held.connection.close()

    assert writes == 1
    assert {len(steps) for steps in histories} == {MAX_SCENARIO_STEPS}
    assert {(steps[-1].kind, steps[-1].result) for steps in histories} == {("ran", "passed")}
