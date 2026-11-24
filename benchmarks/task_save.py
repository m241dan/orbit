"""How long saving one task's change takes on a board of a few hundred tasks.

Run with ``uv run python benchmarks/task_save.py``: it saves a session holding ``TASKS`` tasks
through the session keeper into a SQLite store in a temporary directory, then times saving it
again after each of ``CHANGES`` changes to one task, as a fix attempt starting makes, and prints
the median and the slowest.
"""

import asyncio
import statistics
import tempfile
import time
from pathlib import Path

from orbit.agent.application.keeper import Contents, SessionKeeper
from orbit.agent.application.storage_halt import StorageHalt
from orbit.agent.domain.board import TaskBoard
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import Event, TaskSpec, Usage

TASKS = 300
CHANGES = 200
PROMPT = "Add the parser\n\n" + "Where, change, keep and done. " * 20


async def _ignored(event: Event) -> None:
    """Drops ``event``: nothing here reads what the keeper publishes."""


def _contents(board: TaskBoard) -> Contents:
    """What a session holding ``board``'s tasks, and nothing else, saves, with the changes to
    them since this was last asked."""
    return Contents(
        role_settings={},
        conversations={},
        tasks=board.tasks,
        reviews=None,
        spent=Usage(),
        last_task=board.last_id,
        changed=board.take_changes(),
    )


async def _timed_saves(state: Path) -> list[float]:
    """The seconds each save of one task's change took, in a store in ``state``."""
    store = await SqliteStore.open(state)
    try:
        registered = await WorkspaceRegistry(store).find_or_register(str(state / "repo"))
        keeper = SessionKeeper(
            store.workspace_view(registered.workspace_id), _ignored, StorageHalt(_ignored)
        )
        board = TaskBoard()
        ids = [board.add(TaskSpec(prompt=PROMPT)) for _ in range(TASKS)]
        await keeper.save(lambda: _contents(board))
        durations: list[float] = []
        for change in range(1, CHANGES + 1):
            board.set_attempt(ids[change % TASKS], change, CHANGES)
            start = time.perf_counter()
            await keeper.save(lambda: _contents(board))
            durations.append(time.perf_counter() - start)
        await keeper.close()
        return durations
    finally:
        await store.close()


def main() -> None:
    """Print how long one task's change took to save, the median and the slowest."""
    with tempfile.TemporaryDirectory() as state:
        durations = asyncio.run(_timed_saves(Path(state)))
    median = statistics.median(durations) * 1000
    slowest = max(durations) * 1000
    print(f"{TASKS} tasks, {CHANGES} changes: median {median:.2f} ms, slowest {slowest:.2f} ms")


if __name__ == "__main__":
    main()
