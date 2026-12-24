import pytest

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.ports import StoreFailed
from orbit.agent.domain.task_briefs import shorten_tasks
from orbit.protocol import (
    PROTOCOL_VERSION,
    UNKNOWN,
    Attach,
    CommandRefused,
    Event,
    EventEnvelope,
    Hello,
    History,
    HistoryPage,
    Notice,
    ShowTask,
    Snapshot,
    TaskChanged,
    TasksChanged,
    TaskShown,
    TaskSpec,
    TaskStarted,
    TaskState,
    TaskStatus,
)
from tests.agent_fakes import WORKSPACE, FakeStore, connect, put_on_board
from tests.attach_fakes import EARLIER, OPEN, outcome, snapshot_in, stored, workspace
from tests.connection_helpers import joined, received, say

PROMPT = "Add a flag\n\nIt says how fast to go."
WHOLE = TaskState(id="t1", task=TaskSpec(prompt=PROMPT), status="completed")
BRIEF = TaskState(id="t1", task=TaskSpec(prompt="Add a flag"), status="completed", brief=True)


def with_whole_task() -> FakeStore:
    store = stored()
    store.saved[0] = store.saved[0].model_copy(update={"tasks": (WHOLE,)})
    return store


async def viewed(store: FakeStore, brief_tasks: bool) -> tuple[SessionConnection, Snapshot]:
    connection = connect(workspace(store))
    hello = Hello(client="web", protocol_version=PROTOCOL_VERSION, brief_tasks=brief_tasks)
    await say(connection, "hello", hello)
    await say(connection, "attach", Attach(workspace=WORKSPACE, session=EARLIER))
    return connection, snapshot_in(await received(connection))


async def test_a_frontend_asking_for_brief_tasks_gets_a_finished_ones_title_alone() -> None:
    _, snapshot = await viewed(with_whole_task(), brief_tasks=True)
    assert snapshot.tasks == (BRIEF,)


async def test_a_frontend_not_asking_for_brief_tasks_gets_them_whole() -> None:
    _, snapshot = await viewed(with_whole_task(), brief_tasks=False)
    assert snapshot.tasks == (WHOLE,)


STARTED = EventEnvelope(seq=3, session=EARLIER, payload=TaskStarted(task_id="t1"))


async def test_a_task_the_transcript_starts_comes_whole_with_it() -> None:
    store = with_whole_task()
    store.logged.append(STARTED)
    _, snapshot = await viewed(store, brief_tasks=True)
    assert snapshot.tasks == (WHOLE,)


@pytest.mark.parametrize(("before", "tasks"), [(4, (WHOLE,)), (3, ())])
async def test_a_page_of_history_brings_the_tasks_it_starts_whole(
    before: int, tasks: tuple[TaskState, ...]
) -> None:
    store = with_whole_task()
    store.logged.append(STARTED)
    connection, _ = await viewed(store, brief_tasks=True)
    await say(connection, "page", History(session=EARLIER, before_seq=before))
    [page] = [e for e in await received(connection) if isinstance(e, HistoryPage)]
    assert page.tasks == tasks


async def test_a_page_of_the_open_sessions_history_brings_its_tasks_too() -> None:
    store = FakeStore()
    session = workspace(store)
    put_on_board(session, TaskSpec(prompt=PROMPT))
    store.logged.append(EventEnvelope(seq=1, session=OPEN, payload=TaskStarted(task_id="1")))
    asker = await joined(session, "a", read=True)
    await say(asker, "page", History(session=OPEN, before_seq=2))
    [page] = [e for e in await received(asker) if isinstance(e, HistoryPage)]
    assert [state.task.prompt for state in page.tasks] == [PROMPT]
    await session.close()


async def test_a_brief_task_is_shown_whole_when_asked_for() -> None:
    connection, _ = await viewed(with_whole_task(), brief_tasks=True)
    await say(connection, "show", ShowTask(session=EARLIER, task="t1"))
    events = await received(connection)
    assert TaskShown(session=EARLIER, task=WHOLE) in events


async def test_the_open_sessions_task_is_shown_to_the_one_asking_alone() -> None:
    session = workspace(FakeStore())
    put_on_board(session, TaskSpec(prompt=PROMPT))
    asker, other = await joined(session, "a", read=True), await joined(session, "b", read=True)
    await received(asker)
    await say(asker, "show", ShowTask(session=OPEN, task="1"))
    shown = [e.task.task.prompt for e in await received(asker) if isinstance(e, TaskShown)]
    assert shown == [PROMPT]
    assert not [e for e in await received(other) if isinstance(e, TaskShown)]
    await session.close()


@pytest.mark.parametrize(
    ("session", "message"),
    [(EARLIER, "No task with id 't9'."), (OPEN, "No task with id 't9'."), ("gone", "gone")],
)
async def test_a_task_or_session_there_is_none_of_is_refused(session: str, message: str) -> None:
    connection, _ = await viewed(with_whole_task(), brief_tasks=True)
    await say(connection, "show", ShowTask(session=session, task="t9"))
    refused = outcome(await received(connection))
    assert isinstance(refused, CommandRefused)
    assert refused.code == UNKNOWN and message in refused.message


async def test_a_task_is_refused_while_the_sessions_cant_be_listed() -> None:
    store = with_whole_task()
    connection, _ = await viewed(store, brief_tasks=True)
    store.list_failure = StoreFailed("The store is gone.")
    await say(connection, "show", ShowTask(session=EARLIER, task="t1"))
    refused = outcome(await received(connection))
    assert isinstance(refused, CommandRefused)
    assert refused.code == UNKNOWN


@pytest.mark.parametrize("status", ["completed", "unverified", "gave_up"])
def test_a_task_that_ended_for_good_is_shortened_wherever_it_is_listed(status: TaskStatus) -> None:
    whole = WHOLE.model_copy(update={"status": status})
    brief = BRIEF.model_copy(update={"status": status})
    assert shorten_tasks(TasksChanged(tasks=(whole,))) == TasksChanged(tasks=(brief,))
    assert shorten_tasks(TaskChanged(task=whole)) == TaskChanged(task=brief)


@pytest.mark.parametrize(
    "status", ["draft", "pending", "running", "verifying", "cancelled", "error"]
)
def test_a_task_that_may_still_run_stays_whole(status: TaskStatus) -> None:
    changed = TaskChanged(task=WHOLE.model_copy(update={"status": status}))
    assert shorten_tasks(changed) == changed


@pytest.mark.parametrize("prompt", ["Add a flag", " \n "])
def test_a_prompt_that_is_its_title_or_has_none_stays_whole(prompt: str) -> None:
    changed = TaskChanged(task=WHOLE.model_copy(update={"task": TaskSpec(prompt=prompt)}))
    assert shorten_tasks(changed) == changed


@pytest.mark.parametrize("event", [Notice(message="hi"), TaskShown(session="s1", task=WHOLE)])
def test_other_events_stay_as_they_are(event: Event) -> None:
    assert shorten_tasks(event) is event
