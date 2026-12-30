from dataclasses import dataclass, field, replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenario_tools import ScenarioProposal
from orbit.agent.domain.scenarios import Scenario, StoredScenario
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    SCENARIO_WRITER,
    ApproveScenarios,
    RemoveTask,
    TaskSpec,
    TaskState,
)
from orbit.tracing import NoSpan, use_span
from tests.agent_fakes import FakeStore, Ticks, host_for
from tests.attach_fakes import EARLIER, OPEN, WHEN
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import SCENARIO
from tests.server_fakes import TASK


@dataclass(frozen=True, eq=False)
class ErrorSpan(NoSpan):
    errors: list[str] = field(default_factory=list)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)


def open_host(store: FakeStore) -> WorkspaceHost:
    return host_for(store=store, clock=Ticks(), new_id=lambda: OPEN)


def list_writers(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]


def read_listing(store: FakeStore, scenario_id: int) -> str:
    return store.scenarios[scenario_id].listing


async def add_running_need(host: WorkspaceHost) -> None:
    task_id = host._board.add(TaskSpec(prompt="Add the login check"))
    host._board.set_status(task_id, "running", WHEN)


async def add_draft(host: WorkspaceHost) -> int:
    added = await host.scenarios.add(replace(SCENARIO, session_id=OPEN))
    assert isinstance(added, StoredScenario)
    return added.id


async def tell(host: WorkspaceHost, command: ApproveScenarios | RemoveTask) -> None:
    connection = await joined(host, "owner", read=True)
    await say(connection, "command", command)
    await received(connection)


async def approve(host: WorkspaceHost, scenario_id: int) -> None:
    await tell(host, ApproveScenarios(scenario_ids=(scenario_id,)))


async def remove(host: WorkspaceHost, task_id: str) -> None:
    await tell(host, RemoveTask(task_id=task_id))


async def propose_draft(host: WorkspaceHost) -> None:
    tools = host._desk.scenario_tools
    assert tools is not None
    proposal = ScenarioProposal("A draft", "Given, When, Then.", ("1",), "the login endpoint")
    await tools.propose(proposal, SCENARIO_WRITER)


async def holding_late_line() -> FakeStore:
    store = FakeStore()
    need = TaskState(id="1", task=TASK, status="completed")
    record = SessionRecord(
        id=EARLIER, name="old work", created=WHEN, last_active=WHEN, tasks=(need,), last_task=1
    )
    store.saved.append(record)
    scenario: Scenario = replace(SCENARIO, session_id=EARLIER, approval="approved", listing="late")
    await store.add_scenario(scenario)
    return store


async def test_removing_a_pending_late_writer_then_proposing_queues_no_new_writer() -> None:
    store = FakeStore()
    host = open_host(store)
    await add_running_need(host)
    scenario_id = await add_draft(host)
    await approve(host, scenario_id)
    [writer] = list_writers(host)

    await remove(host, writer.id)
    await propose_draft(host)
    await host.close()

    assert list_writers(host) == []
    assert read_listing(store, scenario_id) == "listed"


async def test_removing_a_finished_writer_that_never_saved_its_line_queues_none_for_it() -> None:
    host = open_host(FakeStore())
    await add_running_need(host)
    first = await add_draft(host)
    await approve(host, first)
    [writer] = list_writers(host)
    host._board.set_status(writer.id, "completed", WHEN)
    await remove(host, writer.id)
    second = await add_draft(host)

    await approve(host, second)
    await host.close()

    [late] = list_writers(host)
    assert late.task.prompt.startswith("Write hidden scenarios S2\n")
    assert "- S1:" not in late.task.prompt


async def test_a_removed_writers_line_is_not_queued_again_by_a_host_reopened_over_it() -> None:
    store = await holding_late_line()
    first = open_host(store)
    await first.open_latest()
    [writer] = list_writers(first)
    await remove(first, writer.id)
    await first.close()
    second = host_for(store=store, clock=Ticks(), new_id=lambda: "session-2")

    await second.open_latest()
    await second.close()

    assert second.saved_session.id == EARLIER
    assert list_writers(second) == []


async def test_a_listing_the_store_fails_to_save_is_saved_by_the_next_call_queuing_no_writer() -> (
    None
):
    store = FakeStore()
    host = open_host(store)
    await add_running_need(host)
    late = replace(SCENARIO, session_id=OPEN, approval="approved", listing="late")
    added = await host.scenarios.add(late)
    assert isinstance(added, StoredScenario)
    store.scenario_failure = "disk full"

    await host._queue_late_lines()
    unmarked = read_listing(store, added.id)
    store.scenario_failure = None
    await host._queue_late_lines()
    await host.close()

    assert (unmarked, read_listing(store, added.id)) == ("late", "listed")
    [writer] = list_writers(host)
    assert writer.task.prompt.startswith("Write hidden scenarios S1\n")


async def test_a_listing_the_store_fails_to_save_is_noted_on_the_span() -> None:
    store = FakeStore()
    host = open_host(store)
    await add_running_need(host)
    late = replace(SCENARIO, session_id=OPEN, approval="approved", listing="late")
    added = await host.scenarios.add(late)
    assert isinstance(added, StoredScenario)
    store.scenario_failure = "disk full"
    span = ErrorSpan("host")

    with use_span(span):
        await host._queue_late_lines()
    await host.close()

    assert span.errors == [
        "Orbit couldn't record which scenario lines a writer's task lists, so they're queued"
        " again if that task is removed: disk full"
    ]
