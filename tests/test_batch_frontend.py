"""Driving the control plane as a frontend, for the batch runner: greeting it, each command
answered before the next, the catalog and the session viewed noted, the clones waited for, and
the tasks changed noted, and a refused greeting or an ended connection failing as unanswered."""

import asyncio
from collections.abc import Sequence

import pytest

from orbit.agent.application.batch_frontend import UNANSWERED, Driver, Unanswered, open_driver
from orbit.protocol import (
    BUSY,
    GIT_FAILED,
    INCOMPATIBLE,
    AddWorkspace,
    Catalog,
    ErrorOccurred,
    Event,
    Hello,
    NewSession,
    RenameSession,
    TaskChanged,
    TasksChanged,
    TaskSpec,
    TaskState,
    WorkspaceCloning,
)
from tests.overview_fakes import FakeConnection, catalog, refusing

URL = "https://example.com/one.git"
OTHER = "https://example.com/other.git"


async def test_a_greeted_driver_notes_the_catalog_and_closes_its_connection_after() -> None:
    connection = FakeConnection()
    async with open_driver(lambda: connection) as driver:
        assert driver.catalog == catalog()
        assert isinstance(connection.commands[0], Hello)
    assert connection.closed


async def test_a_refused_greeting_is_unanswered_and_still_closes_the_connection() -> None:
    connection = FakeConnection({Hello: refusing(INCOMPATIBLE, "Speak version 3.")})
    with pytest.raises(Unanswered, match=r"Speak version 3\."):
        async with open_driver(lambda: connection):
            pass
    assert connection.closed


async def test_a_connection_ending_before_the_answer_is_unanswered() -> None:
    connection = FakeConnection()

    def end(command_id: str) -> Sequence[Event]:
        connection.end()
        return ()

    connection.answers[AddWorkspace] = end
    driver = Driver(connection)
    with pytest.raises(Unanswered, match=UNANSWERED):
        await driver.ask(AddWorkspace(path="/src/one"))


async def test_asking_each_stops_at_the_first_refusal() -> None:
    connection = FakeConnection({NewSession: refusing(BUSY, "The session is busy.")})
    driver = Driver(connection)

    refusal = await driver.ask_each(
        NewSession(name="batch: x"), RenameSession(session_id="a", name="b")
    )

    assert refusal is not None and refusal.message == "The session is busy."
    assert len(connection.sent) == 1


async def test_asking_each_accepted_gives_no_refusal() -> None:
    driver = Driver(FakeConnection())
    assert await driver.ask_each(NewSession(name="batch: x")) is None


async def test_a_clone_waited_for_gives_its_workspace_once_served() -> None:
    served = Catalog(workspaces=(), agents=(), triggers=(), lanes=())
    connection = FakeConnection()
    driver = Driver(connection)

    await driver.ask(AddWorkspace(url=URL))
    connection.tell(WorkspaceCloning(url=OTHER, phase="Done", workspace="other"))
    connection.tell(WorkspaceCloning(url=URL, phase="Receiving objects", percent=50))
    connection.tell(served)
    connection.tell(WorkspaceCloning(url=URL, phase="Done", workspace="one"))
    workspace = await asyncio.wait_for(driver.wait_for_clone(URL), 5)

    assert workspace == "one"
    assert driver.catalog == served


async def test_a_clone_waited_for_gives_the_error_once_it_fails() -> None:
    connection = FakeConnection()
    driver = Driver(connection)
    failure = ErrorOccurred(code=GIT_FAILED, message="Couldn't clone it.", url=URL)

    await driver.ask(AddWorkspace(url=URL))
    connection.tell(ErrorOccurred(code=GIT_FAILED, message="Not this one.", url=OTHER))
    connection.tell(failure)

    assert await asyncio.wait_for(driver.wait_for_clone(URL), 5) == failure


async def test_task_changes_read_are_noted_in_the_tasks() -> None:
    connection = FakeConnection()
    driver = Driver(connection)
    one = TaskState(id="1", task=TaskSpec(prompt="One."))
    two = TaskState(id="2", task=TaskSpec(prompt="Two."))

    connection.tell(TasksChanged(tasks=(one, two)))
    connection.tell(TaskChanged(task=two.model_copy(update={"status": "completed"})))
    await driver.ask(NewSession(name="batch: x"))

    assert [(task.id, task.status) for task in driver.tasks] == [
        ("1", "pending"),
        ("2", "completed"),
    ]
