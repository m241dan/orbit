"""How long saving one change to a board's tasks takes on a board of a few hundred tasks.

Run with ``uv run python benchmarks/task_save.py``: for each kind of change, it saves a session
holding ``TASKS`` tasks through the session keeper into a SQLite store in a temporary directory,
then times saving it again after each of ``CHANGES`` such changes, and prints the median and the
slowest. The changes are to one task, as a fix attempt starting makes; a task added at the front,
which shifts every other; and a task near the front taken off, which shifts those after it.
"""

import asyncio
import statistics
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from orbit.agent.application.keeper import Contents, SessionKeeper
from orbit.agent.application.storage_halt import HaltHooks, StorageHalt
from orbit.agent.domain.board import TaskBoard
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import Event, EventEnvelope, TaskSpec, Usage

TASKS = 300
CHANGES = 200
PROMPT = "Add the parser\n\n" + "Where, change, keep and done. " * 20

Change = Callable[[TaskBoard, Sequence[str], int], object]
"""A change to a board, given the ids of the tasks it started with and the change's number."""


def _set_attempt(board: TaskBoard, ids: Sequence[str], change: int) -> None:
    """Start fix attempt ``change`` of one of ``board``'s tasks."""
    board.set_attempt(ids[change % len(ids)], change, CHANGES)


def _add_first(board: TaskBoard, ids: Sequence[str], change: int) -> None:
    """Add a task at the front of ``board``."""
    board.add_first(TaskSpec(prompt=PROMPT))


def _remove_near_the_front(board: TaskBoard, ids: Sequence[str], change: int) -> None:
    """Take the second of ``board``'s tasks off, then add one at the end so it keeps its size."""
    board.remove(board.tasks[1].id)
    board.add(TaskSpec(prompt=PROMPT))


CASES: dict[str, Change] = {
    "set an attempt": _set_attempt,
    "add first": _add_first,
    "remove near the front": _remove_near_the_front,
}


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


async def _divert_nothing() -> tuple[Sequence[EventEnvelope], str | None]:
    """Divert no event, as the saves timed here log none."""
    return (), None


async def _stop_nothing() -> None:
    """Stop no work and retry no write, as none runs here."""


async def _timed_saves(state: Path, change: Change) -> list[float]:
    """The seconds each save of a ``change`` took, in a store in ``state``."""
    store = await SqliteStore.open(state)
    try:
        registered = await WorkspaceRegistry(store).find_or_register(str(state / "repo"))
        halt = StorageHalt(_ignored, HaltHooks(_divert_nothing, _stop_nothing, _stop_nothing))
        keeper = SessionKeeper(store.workspace_view(registered.workspace_id), _ignored, halt)
        board = TaskBoard()
        ids = [board.add(TaskSpec(prompt=PROMPT)) for _ in range(TASKS)]
        await keeper.save(lambda: _contents(board))
        durations: list[float] = []
        for number in range(1, CHANGES + 1):
            change(board, ids, number)
            start = time.perf_counter()
            await keeper.save(lambda: _contents(board))
            durations.append(time.perf_counter() - start)
        await keeper.close()
        return durations
    finally:
        await store.close()


def _measured(change: Change) -> list[float]:
    """The seconds each save of a ``change`` took, in a fresh store."""
    with tempfile.TemporaryDirectory() as state:
        return asyncio.run(_timed_saves(Path(state), change))


def main() -> None:
    """Print how long each kind of change took to save, the median and the slowest."""
    for name, change in CASES.items():
        durations = _measured(change)
        median = statistics.median(durations) * 1000
        slowest = max(durations) * 1000
        print(
            f"{name}: {TASKS} tasks, {CHANGES} changes: "
            f"median {median:.2f} ms, slowest {slowest:.2f} ms"
        )


if __name__ == "__main__":
    main()
