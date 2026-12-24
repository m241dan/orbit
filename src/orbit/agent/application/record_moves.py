import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import PurePath

from orbit.agent.application.failures import ReportedOnce, outcome
from orbit.agent.application.ports import FileNames, Publish, SessionStore, StoreFailed
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.records import (
    clashing_records,
    moved_note,
    moved_records,
    named_records,
    planner_note,
    record_directories,
)
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.protocol import INTERNAL, Notice


@dataclass(frozen=True)
class MoveHooks:
    names: FileNames
    publish: Publish
    tell_planner: Callable[[str], None]


class RecordMoves:
    """A failing read of the moves kept is reported, and a failing save halts the session and is
    kept, with those after it, to be saved when the halt is retried. Nothing is saved while it's
    halted."""

    write = FailedWrite.RECORD_MOVES

    def __init__(self, tasks: Tasks, store: SessionStore, halt: Halting, hooks: MoveHooks) -> None:
        self._tasks = tasks
        self._store = store
        self._halt = halt
        self._hooks = hooks
        self._reads = ReportedOnce(hooks.publish, INTERNAL)
        self._pending: dict[str, str] = {}
        self._saving = asyncio.Lock()

    async def move(self, task_id: str, root: str) -> None:
        moves = await self._moves(task_id, root, self._hooks.names)
        if not moves:
            return
        for old, new in moves.items():
            self._hooks.tell_planner(planner_note(old, new))
        await self._tasks.change(lambda board: board.move_records(moves))
        for old, new in moves.items():
            await self._hooks.publish(Notice(message=moved_note(old, new)))
        await self._keep(moves)

    async def _moves(self, task_id: str, root: str, names: FileNames) -> dict[str, str]:
        board = self._tasks.board
        prompt = board.get(task_id).task.prompt
        listings = {
            directory: await asyncio.to_thread(names, str(PurePath(root, directory)))
            for directory in record_directories(prompt)
        }
        if not clashing_records(prompt, listings):
            return {}
        others = named_records(t.task.prompt for t in board.tasks if t.id != task_id)
        return moved_records(prompt, listings, others, await self._logged())

    async def _logged(self) -> Mapping[str, str]:
        return await self._reads.value(self._store.load_record_moves()) or {}

    async def _keep(self, moves: Mapping[str, str]) -> None:
        store = self._store
        self._pending |= moves
        async with self._saving:
            await written(self._halt, self.write, lambda: self._save(store))

    async def retry(self) -> StoreFailed | None:
        """Keep the moves not yet kept even though the session is halted, as resuming does."""
        async with self._saving:
            return await self._save(self._store)

    async def _save(self, store: SessionStore) -> StoreFailed | None:
        if not self._pending:
            return None
        pending = dict(self._pending)
        error = await outcome(store.save_record_moves(pending))
        if isinstance(error, StoreFailed):
            return error
        self._pending = {old: new for old, new in self._pending.items() if pending.get(old) != new}
        return None
