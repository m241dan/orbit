"""A crew: many tasks owned together, each forgotten as it ends, as a server owns its clients,
and all stopped and awaited on close."""

import asyncio
from collections.abc import Coroutine
from typing import Any

from orbit.execution.cancelling import stop_all


class Crew:
    """Owns many tasks, each forgotten as it ends: a task that fails or is cancelled ends only
    itself. A task it started that raises has its error sent to the event loop's exception
    handler, as nothing awaits it; a tracked task's error is left to whatever runs it, such as
    the server whose handler it is. Closing stops and awaits every task, one joining meanwhile
    included, and any joining once closed is cancelled at once."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._closed = False

    def __len__(self) -> int:
        """How many tasks the crew owns now."""
        return len(self._tasks)

    def start(self, work: Coroutine[Any, Any, None]) -> None:
        """Run ``work`` as a task of the crew's own; once closed, it never runs."""
        task = asyncio.create_task(work)
        self._hold(task)
        task.add_done_callback(_report_failure)

    def track(self) -> None:
        """Own the task running now, such as a server's handler for one client, till it ends;
        once closed, it is cancelled."""
        task = asyncio.current_task()
        assert task is not None
        self._hold(task)

    async def close(self) -> None:
        """Stop every task and wait for them all to end, those joining meanwhile included;
        cancelled meanwhile, this is cancelled once they have ended."""
        self._closed = True
        while self._tasks:
            stopping = tuple(self._tasks)
            await stop_all(stopping)
            # The tasks this pass just stopped and awaited are dropped here, as awaiting tasks
            # that have already ended may never yield to the event loop, so their done callbacks
            # would never run to drop them.
            self._tasks.difference_update(stopping)

    def _hold(self, task: asyncio.Task[Any]) -> None:
        """Hold ``task`` till it ends; cancel it if closed."""
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        if self._closed:
            task.cancel()


def _report_failure(task: asyncio.Task[Any]) -> None:
    """Send the error ``task`` ended with, if any, to the event loop's exception handler."""
    error = None if task.cancelled() else task.exception()
    if error is not None:
        context = {"message": "A crew's task failed", "exception": error, "task": task}
        task.get_loop().call_exception_handler(context)
