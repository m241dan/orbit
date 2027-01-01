import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import cast

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.ports import SessionStore
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.domain.scenario_tools import MAX_LIVE_SCENARIOS
from orbit.agent.domain.scenarios import WRITTEN_SCENARIO, Scenario, StoredScenario
from orbit.protocol import (
    WRITER_SCENARIO_AUTHOR,
    Event,
    ScenarioChanged,
    TaskChanged,
    TaskSpec,
    TaskState,
    TaskStatus,
)

SESSION = "s1"
NEEDS_EACH = 4
CHANGED = "7"


def make_task(task_id: str, status: TaskStatus) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=f"Task {task_id}"), status=status)


def make_scenario(number: int) -> Scenario:
    needs = tuple(str(number * NEEDS_EACH + need) for need in range(NEEDS_EACH))
    return Scenario(
        session_id=SESSION,
        title=f"Behaviour {number}",
        sentence="Given a login, when it expires, then it is refused.",
        interface="the login endpoint",
        needs=needs,
        author=WRITER_SCENARIO_AUTHOR,
        at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
        writing=WRITTEN_SCENARIO,
    )


class _Board:
    """The board of every task the scenarios need, all running, and the events published."""

    def __init__(self) -> None:
        count = MAX_LIVE_SCENARIOS * NEEDS_EACH
        self.tasks = {str(n): make_task(str(n), "running") for n in range(count)}
        self.published: list[Event] = []

    async def publish(self, event: Event) -> None:
        self.published.append(event)

    def toggle_need(self) -> TaskChanged:
        status: TaskStatus = "running" if self.tasks[CHANGED].status == "gave_up" else "gave_up"
        self.tasks = {**self.tasks, CHANGED: make_task(CHANGED, status)}
        return TaskChanged(task=self.tasks[CHANGED])


class _HeldStore:
    """The scenario methods of a session store over :attr:`scenarios`, held in memory."""

    def __init__(self, scenarios: Sequence[Scenario]) -> None:
        self.scenarios = dict(enumerate(scenarios, start=1))

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        return tuple(
            StoredScenario(scenario_id, scenario)
            for scenario_id, scenario in self.scenarios.items()
            if scenario.session_id == session_id
        )


async def _open(board: _Board) -> Scenarios:
    store = _HeldStore([make_scenario(number) for number in range(MAX_LIVE_SCENARIOS)])
    scenarios = Scenarios(cast(SessionStore, store), board.publish)
    scenarios.find_task = lambda task_id: board.tasks.get(task_id)
    await scenarios.open(SESSION)
    return scenarios


def test_republishing_blocks_as_one_task_of_the_most_live_scenarios_changes(
    benchmark: BenchmarkFixture,
) -> None:
    loop = asyncio.new_event_loop()
    board = _Board()
    scenarios = loop.run_until_complete(_open(board))

    def toggle() -> tuple[tuple[TaskChanged], dict[str, object]]:
        return (board.toggle_need(),), {}

    heard: list[TaskChanged] = []

    def hear(event: TaskChanged) -> None:
        heard.append(event)
        loop.run_until_complete(scenarios.hear_tasks(event))

    try:
        benchmark.pedantic(hear, setup=toggle, rounds=200)  # type: ignore[no-untyped-call]
    finally:
        loop.close()

    changed = [event for event in board.published if isinstance(event, ScenarioChanged)]
    assert len(changed) == len(heard)
    assert {event.scenario_id for event in changed} == {int(CHANGED) // NEEDS_EACH + 1}
