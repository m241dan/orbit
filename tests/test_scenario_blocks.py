from dataclasses import replace

from orbit.agent.application.scenarios import Scenarios
from orbit.agent.domain.scenarios import Scenario, StoredScenario, approve_scenario
from orbit.execution import ignore_awaited
from orbit.protocol import (
    PLANNER,
    Event,
    Notice,
    ScenarioChanged,
    TaskChanged,
    TaskListChanged,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from tests.agent_fakes import FakeStore, session_for
from tests.scenario_helpers import SCENARIO
from tests.waiting import eventually

SESSION = "s1"


def task(task_id: str, status: TaskStatus, commit: str | None = None) -> TaskState:
    return TaskState(
        id=task_id, task=TaskSpec(prompt=f"Task {task_id}"), status=status, commit=commit
    )


class Board:
    """The tasks a session's board holds, by id, as :class:`Scenarios` looks them up."""

    def __init__(self, *tasks: TaskState) -> None:
        self.tasks = {state.id: state for state in tasks}

    def put(self, state: TaskState) -> TaskChanged:
        self.tasks = {**self.tasks, state.id: state}
        return TaskChanged(task=state)

    def find(self, task_id: str) -> TaskState | None:
        return self.tasks.get(task_id)


async def scenarios_over(board: Board, *added: Scenario) -> tuple[Scenarios, list[Event]]:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    scenarios = Scenarios(FakeStore(), publish)
    scenarios.find_task = board.find
    await scenarios.open(SESSION)
    for scenario in added:
        await scenarios.add(scenario)
    published.clear()
    return scenarios, published


def needing(*needs: str) -> Scenario:
    return replace(SCENARIO, session_id=SESSION, needs=needs)


def blocks(published: list[Event]) -> list[tuple[int, str | None]]:
    return [
        (event.scenario_id, event.blocked_by)
        for event in published
        if isinstance(event, ScenarioChanged)
    ]


async def test_a_need_giving_up_republishes_only_the_scenarios_needing_it_blocked_by_it() -> None:
    board = Board(task("1", "running"), task("2", "running"))
    scenarios, published = await scenarios_over(board, needing("1"), needing("2"), needing("2"))

    await scenarios.hear_tasks(board.put(task("2", "gave_up")))

    assert blocks(published) == [(2, "2"), (3, "2")]
    assert [shown.blocked_by for shown in scenarios.snapshot] == [None, "2", "2"]


async def test_a_task_change_that_blocks_nothing_new_publishes_nothing() -> None:
    board = Board(task("1", "running"), task("2", "running"))
    scenarios, published = await scenarios_over(board, needing("1"))

    await scenarios.hear_tasks(board.put(task("1", "completed", commit="abc123")))
    await scenarios.hear_tasks(board.put(task("2", "gave_up")))
    await scenarios.hear_tasks(Notice(message="Not a task."))

    assert published == []


async def test_a_need_ending_again_as_it_was_publishes_its_scenario_once() -> None:
    board = Board(task("1", "running"))
    scenarios, published = await scenarios_over(board, needing("1"))

    await scenarios.hear_tasks(board.put(task("1", "gave_up")))
    await scenarios.hear_tasks(board.put(task("1", "gave_up").model_copy(update={"reason": "x"})))

    assert blocks(published) == [(1, "1")]


async def test_a_blocking_need_removed_or_landed_at_last_republishes_its_scenario_unblocked() -> (
    None
):
    board = Board(task("1", "gave_up"), task("2", "error"))
    scenarios, published = await scenarios_over(board, needing("1"), needing("2"))
    board.tasks = {"2": task("2", "completed", commit="abc123")}

    await scenarios.hear_tasks(
        TaskListChanged(changed=(board.tasks["2"],), removed=("1",), order=("2",))
    )

    assert sorted(blocks(published)) == [(1, None), (2, None)]


async def test_a_scenario_added_or_changed_is_published_with_what_blocks_it() -> None:
    board = Board(task("1", "gave_up"))
    scenarios, published = await scenarios_over(board)

    added = await scenarios.add(needing("1"))
    assert isinstance(added, StoredScenario)
    await scenarios.change(added.id, approve_scenario)

    assert blocks(published) == [(1, "1"), (1, "1")]


async def test_a_scenario_opened_blocked_isnt_published_again_until_that_changes() -> None:
    board = Board(task("1", "gave_up"))
    store = FakeStore()
    await Scenarios(store, ignore_awaited).add(needing("1"))
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    scenarios = Scenarios(store, publish)
    scenarios.find_task = board.find
    await scenarios.open(SESSION)
    await scenarios.hear_tasks(board.put(task("1", "gave_up")))

    assert published == []
    assert [shown.blocked_by for shown in scenarios.snapshot] == ["1"]


async def test_another_sessions_scenarios_are_read_blocked_by_nothing() -> None:
    board = Board(task("1", "gave_up"))
    store = FakeStore()
    await Scenarios(store, ignore_awaited).add(replace(needing("1"), session_id="s2"))
    scenarios = Scenarios(store, ignore_awaited)
    scenarios.find_task = board.find
    await scenarios.open(SESSION)

    assert [shown.blocked_by for shown in await scenarios.read("s2")] == [None]


def blocked(store: FakeStore) -> list[tuple[int, str]]:
    return [
        (payload.scenario_id, payload.blocked_by)
        for envelope in store.logged
        if isinstance(payload := envelope.payload, ScenarioChanged)
        and payload.blocked_by is not None
    ]


async def test_a_hosts_scenario_is_published_blocked_by_its_need_once_that_gives_up() -> None:
    store = FakeStore()
    host, _, _ = session_for(store=store)
    task_id = host._board.add_draft(TaskSpec(prompt="Add it\n\nDo it."), PLANNER)
    host._board.accept(task_id)
    added = await host.scenarios.add(replace(SCENARIO, session_id="session-1", needs=(task_id,)))
    assert isinstance(added, StoredScenario)

    await host._tasks.finish(task_id, "gave_up", "It couldn't be done.")

    await eventually(lambda: blocked(store) == [(added.id, task_id)])
    await host.close()
