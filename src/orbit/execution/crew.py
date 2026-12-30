import asyncio
from collections.abc import Coroutine
from typing import Any

from orbit.execution.cancelling import stop_all


class Crew:
    """Owns many tasks, each forgotten as it ends. A started task's error goes to the event
    loop's exception handler; a tracked task's is left to whatever runs it. Any task joining once
    closed is cancelled at once."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._closed = False

    def __len__(self) -> int:
        return len(self._tasks)

    def start(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._hold(task)
        task.add_done_callback(_report_failure)

    def track(self) -> None:
        """Own the task running now till it ends; once closed, it is cancelled."""
        task = asyncio.current_task()
        assert task is not None
        self._hold(task)

    async def run[T](self, work: Coroutine[Any, Any, T]) -> T:
        """The result of ``work``, run as a task of its own till it ends, its error left to the
        caller; closing cancels it, and once closed it is cancelled at once."""
        task = asyncio.create_task(work)
        self._hold(task)
        return await task

    async def close(self) -> None:
        """Stop every task and wait for them all to end, those joining meanwhile included."""
        self._closed = True
        await self.stop()

    async def stop(self) -> None:
        """Stop every task and wait for them all to end, those joining meanwhile included,
        leaving the crew open to new ones."""
        while self._tasks:
            stopping = tuple(self._tasks)
            await stop_all(stopping)
            self._tasks.difference_update(stopping)

    def _hold(self, task: asyncio.Task[Any]) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        if self._closed:
            task.cancel()


def _report_failure(task: asyncio.Task[Any]) -> None:
    error = None if task.cancelled() else task.exception()
    if error is not None:
        context = {"message": "A crew's task failed", "exception": error, "task": task}
        task.get_loop().call_exception_handler(context)
