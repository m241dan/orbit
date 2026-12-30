from dataclasses import dataclass, field, replace

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenarios import Scenario, ScenarioListing
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import SCENARIO_ORIGIN, SCENARIO_WRITER, TaskSpec, TaskState, TaskStatus
from orbit.tracing import NoSpan, use_span
from tests.agent_fakes import OWNER, FakeLock, FakeStore, Ticks, host_for
from tests.attach_fakes import EARLIER, OPEN, WHEN
from tests.scenario_helpers import SCENARIO
from tests.server_fakes import TASK
from tests.waiting import eventually

WRITER = TaskState(
    id="2",
    task=TaskSpec(prompt="Write hidden scenarios S1\n\n- S1: A late login", role=SCENARIO_WRITER),
    status="pending",
    origin=SCENARIO_ORIGIN,
)


@dataclass(frozen=True, eq=False)
class ErrorSpan(NoSpan):
    errors: list[str] = field(default_factory=list)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)


def list_writers(host: WorkspaceHost) -> list[TaskState]:
    return [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]


def read_listing(store: FakeStore) -> str:
    return store.scenarios[1].listing


async def holding_line(
    status: TaskStatus = "completed",
    others: tuple[TaskState, ...] = (),
    listing: ScenarioListing = "unlisted",
) -> FakeStore:
    store = FakeStore()
    tasks = (TaskState(id="1", task=TASK, status=status), *others)
    store.saved.append(
        SessionRecord(
            id=EARLIER, name="old work", created=WHEN, last_active=WHEN, tasks=tasks, last_task=2
        )
    )
    line: Scenario = replace(SCENARIO, session_id=EARLIER, approval="approved", listing=listing)
    await store.add_scenario(line)
    return store


async def open_and_close(host: WorkspaceHost) -> WorkspaceHost:
    await host.open_latest()
    await host.close()
    return host


def open_host(store: FakeStore, new_id: str = OPEN) -> WorkspaceHost:
    return host_for(store=store, clock=Ticks(), new_id=lambda: new_id)


async def test_an_undecided_line_whose_need_landed_gets_one_writer_on_open() -> None:
    store = await holding_line()

    host = await open_and_close(open_host(store))

    assert [writer.task.prompt.split("\n")[0] for writer in list_writers(host)] == [
        "Write hidden scenarios S1"
    ]
    assert read_listing(store) == "listed"


async def test_an_undecided_line_whose_need_is_a_draft_gets_no_writer_and_is_on_time() -> None:
    store = await holding_line("draft")

    host = await open_and_close(open_host(store))

    assert list_writers(host) == []
    assert read_listing(store) == "on_time"


async def test_an_undecided_line_a_writer_already_lists_gets_none_and_is_marked_listed() -> None:
    store = await holding_line(others=(WRITER,))

    host = await open_and_close(open_host(store))

    assert list_writers(host) == [WRITER]
    assert read_listing(store) == "listed"


async def test_opening_an_undecided_line_twice_queues_its_writer_once() -> None:
    store = await holding_line()
    await open_and_close(open_host(store))

    second = await open_and_close(open_host(store, "session-2"))

    assert second.saved_session.id == EARLIER
    assert len(list_writers(second)) == 1


async def test_a_line_decided_on_time_as_approved_is_not_decided_again_on_open() -> None:
    store = await holding_line(listing="on_time")

    host = await open_and_close(open_host(store))

    assert list_writers(host) == []
    assert read_listing(store) == "on_time"


async def test_a_read_only_host_leaves_an_undecided_line_undecided() -> None:
    store = await holding_line()
    host = host_for(store=store, clock=Ticks(), new_id=lambda: OPEN, owner=OWNER, lock=FakeLock())

    await open_and_close(host)

    assert list_writers(host) == []
    assert read_listing(store) == "unlisted"


async def test_a_decision_the_store_fails_to_save_queues_nothing_and_is_made_at_the_next_open() -> (
    None
):
    store = await holding_line()
    store.scenario_failure = "disk full"
    first = await open_and_close(open_host(store))
    undecided = read_listing(store)
    store.scenario_failure = None

    second = await open_and_close(open_host(store, "session-2"))

    assert (list_writers(first), undecided) == ([], "unlisted")
    assert len(list_writers(second)) == 1


async def test_a_decision_the_store_fails_to_save_is_noted_on_the_span() -> None:
    store = await holding_line()
    store.scenario_failure = "disk full"
    span = ErrorSpan("host")

    with use_span(span):
        await open_and_close(open_host(store))

    assert span.errors == [
        "Orbit couldn't record which scenario lines approved before an upgrade are late, so"
        " they're decided again when the session's scenarios are next read: disk full"
    ]


async def test_a_started_host_rereading_an_undecided_open_line_queues_its_writer() -> None:
    store = FakeStore()
    await store.add_scenario(
        replace(SCENARIO, session_id=OPEN, approval="approved", listing="unlisted")
    )
    host = open_host(store)
    task_id = host._board.add(TaskSpec(prompt="Add the login check"))
    host._board.set_status(task_id, "running", WHEN)

    host.start_background()
    await eventually(lambda: read_listing(store) == "listed")
    await host.close()

    assert [writer.task.prompt.split("\n")[0] for writer in list_writers(host)] == [
        "Write hidden scenarios S1"
    ]


async def test_a_closing_host_leaves_an_undecided_line_undecided() -> None:
    store = await holding_line()
    host = open_host(store)
    host._closing = True

    await open_and_close(host)

    assert list_writers(host) == []
    assert read_listing(store) == "unlisted"
