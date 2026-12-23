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


def _set_attempt(board: TaskBoard, ids: Sequence[str], change: int) -> None:
    board.set_attempt(ids[change % len(ids)], change, CHANGES)


def _add_first(board: TaskBoard, ids: Sequence[str], change: int) -> None:
    board.add_first(TaskSpec(prompt=PROMPT))


def _remove_near_the_front(board: TaskBoard, ids: Sequence[str], change: int) -> None:
    board.remove(board.tasks[1].id)
    board.add(TaskSpec(prompt=PROMPT))


CASES: dict[str, Change] = {
    "set an attempt": _set_attempt,
    "add first": _add_first,
    "remove near the front": _remove_near_the_front,
}


async def _ignored(event: Event) -> None: ...


def _contents(board: TaskBoard) -> Contents:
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
    return (), None


async def _stop_nothing() -> None: ...


async def _timed_saves(state: Path, change: Change) -> list[float]:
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
    with tempfile.TemporaryDirectory() as state:
        return asyncio.run(_timed_saves(Path(state), change))


def main() -> None:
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
