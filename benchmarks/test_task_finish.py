import asyncio
import itertools
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.task_briefs import shorten_tasks
from orbit.agent.external import sqlite_log
from orbit.agent.external.sqlite_schema import open_database
from orbit.agent.external.workspace_registry import register
from orbit.protocol import Event, EventEnvelope, TaskSpec, encode

SIZES = (50, 500, 1_500)
CONNECTIONS = 2
SESSION = "s1"
PROMPT = "Add the parser\n\n" + "Where, change, keep and done. " * 20


class _Published:
    """Each event stamped, logged in SQLite and sent to :data:`CONNECTIONS` connections, each
    shortening its finished tasks as a frontend asking for brief tasks gets them."""

    def __init__(self, connection: sqlite3.Connection, workspace: str) -> None:
        self._connection = connection
        self._workspace = workspace
        self._seqs = itertools.count(1)
        self.sent: list[str] = []

    async def publish(self, event: Event) -> None:
        envelope = EventEnvelope(seq=next(self._seqs), session=SESSION, payload=event)
        sqlite_log.append(self._connection, self._workspace, SESSION, [envelope])
        self.sent = [
            encode(envelope.__replace__(payload=shorten_tasks(event))) for _ in range(CONNECTIONS)
        ]


@pytest.fixture
def database(tmp_path: Path) -> Iterator[tuple[sqlite3.Connection, str]]:
    connection = open_database(tmp_path / "orbit.db")
    registered = register(connection, tmp_path, None)
    yield connection, registered.workspace_id
    connection.close()


def _make_board(size: int) -> TaskBoard:
    board = TaskBoard()
    for _ in range(size):
        board.add(TaskSpec(prompt=PROMPT))
    return board


@pytest.mark.parametrize("size", SIZES, ids=[f"{size} tasks" for size in SIZES])
def test_finishing_a_task_through_publish_store_and_two_connections(
    benchmark: BenchmarkFixture, database: tuple[sqlite3.Connection, str], size: int
) -> None:
    published = _Published(*database)
    tasks = Tasks(_make_board(size), published.publish)
    loop = asyncio.new_event_loop()
    loop.run_until_complete(tasks.publish())
    finishing = itertools.cycle(state.id for state in tasks.board.tasks)

    def finish() -> None:
        loop.run_until_complete(tasks.finish(next(finishing), "completed"))

    try:
        benchmark(finish)
    finally:
        loop.close()

    assert len(published.sent) == CONNECTIONS
