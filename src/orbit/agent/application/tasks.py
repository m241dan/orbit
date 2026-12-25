import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial

from orbit.agent.application.ports import Publish
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.protocol import Event, TaskChanged, TaskMerged, TaskStatus, Usage

Changed = Callable[[], Awaitable[None]]

IdMaker = Callable[[], str]


def read_utc_clock() -> datetime:
    return datetime.now(UTC)


def make_id() -> str:
    return uuid.uuid4().hex


async def unchanged() -> None: ...


async def ignore_refusal(error: Refused) -> None:
    pass


class Tasks:
    """Each change made through it is published, then ``changed`` called, but for a turn's usage,
    which waits for the next change to be acted on."""

    def __init__(
        self,
        board: TaskBoard,
        publish: Publish,
        changed: Changed = unchanged,
        clock: Callable[[], datetime] = read_utc_clock,
    ) -> None:
        self._board = board
        self._publish = publish
        self._changed = changed
        self._clock = clock
        self._moved = asyncio.Event()

    @property
    def board(self) -> TaskBoard:
        return self._board

    def now(self) -> datetime:
        return self._clock().astimezone(UTC)

    async def change[T](
        self,
        change: Callable[[TaskBoard], T],
        refused: Callable[[Refused], Awaitable[T]] | None = None,
    ) -> T:
        """If the board refuses ``change`` with :class:`Refused`, nothing is published and the
        refusal escapes, or is handed to ``refused``, whose result is returned; other errors always
        escape."""
        return await self._apply(change, refused, self.publish)

    async def change_task[T](
        self,
        task_id: str,
        change: Callable[[TaskBoard], T],
        refused: Callable[[Refused], Awaitable[T]] | None = None,
    ) -> T:
        """Publish task ``task_id`` alone, which ``change`` must change alone; refused as
        :meth:`change` is."""
        return await self._apply(
            change, refused, partial(self._publish_task, task_id, self._changed)
        )

    async def add_usage(
        self, task_id: str, usage: Usage, refused: Callable[[Refused], Awaitable[None]]
    ) -> None:
        """Leave the change to be acted on with the next, so a turn costs no more as the board
        grows; a refusal, as for a removed task, is handed to ``refused``."""

        def count(board: TaskBoard) -> None:
            board.add_usage(task_id, usage)

        await self._apply(count, refused, partial(self._publish_task, task_id, unchanged))

    async def _apply[T](
        self,
        change: Callable[[TaskBoard], T],
        refused: Callable[[Refused], Awaitable[T]] | None,
        publish: Callable[[], Awaitable[None]],
    ) -> T:
        try:
            result = change(self._board)
        except Refused as exc:
            if refused is None:
                raise
            return await refused(exc)
        await publish()
        return result

    async def publish(self) -> None:
        """Publish what changed in the list since it was last published, whoever changed it."""
        await self._announce(self._board.take_list_change(), self._changed)

    async def _publish_task(self, task_id: str, then: Changed) -> None:
        await self._announce(TaskChanged(task=self._board.get(task_id)), then)

    async def _announce(self, event: Event, then: Changed) -> None:
        await self._publish(event)
        self._moved.set()
        self._moved = asyncio.Event()
        await then()

    async def moved(self) -> None:
        await self._moved.wait()

    async def changed_elsewhere(self) -> None:
        await self._changed()

    async def start(self, task_id: str) -> None:
        await self.change_task(
            task_id, lambda board: board.set_status(task_id, "running", self.now())
        )

    async def note_merge(self, merge: TaskMerged) -> None:
        """Note nothing, and publish nothing, for a task removed meanwhile."""
        task_id, commit = merge.task_id, merge.commit or None
        await self.change_task(
            task_id, lambda board: board.note_merge(task_id, merge.result, commit), ignore_refusal
        )

    async def finish(
        self, task_id: str, status: TaskStatus, reason: str = "", detail: str = ""
    ) -> None:
        """Publish the list's changes, as a completed fix also completes what it fixed."""
        await self.change(lambda board: board.finish(task_id, status, self.now(), reason, detail))
