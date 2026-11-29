"""Keyed jobs: at most one task per key, each forgotten as it ends, its result passed on unless
it was cancelled, and all stopped on close."""

import asyncio
from collections.abc import Callable, Coroutine, KeysView
from functools import partial
from typing import Any

from orbit.execution.cancelling import stop_all

type OnEnded[K, T] = Callable[[K, T], None]
"""Hears the key and result of a job that ended without being cancelled or raising."""


class KeyedJobs[K, T]:
    """Runs at most one job per key, each a task of its own, owned till it ends. A job is
    forgotten as it ends, then, unless it was cancelled, ``on_ended`` is called with its key and
    result. A job that raises is forgotten too, but ``on_ended`` isn't called: its error goes to
    the event loop's exception handler, as a failure nothing awaits is a bug the job should have
    guarded against. Once closed, it starts nothing."""

    def __init__(self, on_ended: OnEnded[K, T]) -> None:
        self._on_ended = on_ended
        self._tasks: dict[K, asyncio.Task[T]] = {}
        self._closed = False

    def __len__(self) -> int:
        """How many jobs run now."""
        return len(self._tasks)

    @property
    def running_keys(self) -> KeysView[K]:
        """The keys of the jobs running now."""
        return self._tasks.keys()

    def is_running(self, key: K) -> bool:
        """Whether a job runs under ``key``."""
        return key in self._tasks

    def start(self, key: K, work: Callable[[], Coroutine[Any, Any, T]]) -> bool:
        """Run ``work()`` as the job under ``key``, unless one runs there already or this is
        closed: whether it was started."""
        if self._closed or key in self._tasks:
            return False
        task = asyncio.create_task(work())
        self._tasks[key] = task
        task.add_done_callback(partial(self._end, key))
        return True

    def cancel(self, key: K) -> None:
        """Cancel the job under ``key``, if one runs, and forget it at once, so a new one may
        start there and the old one's end passes nothing on."""
        task = self._tasks.pop(key, None)
        if task is not None:
            task.cancel()

    async def close(self) -> None:
        """Stop every job and wait for them to end; nothing starts from now on."""
        self._closed = True
        await stop_all(tuple(self._tasks.values()))

    def _end(self, key: K, task: asyncio.Task[T]) -> None:
        """Forget ``task``, the job that ran under ``key``, unless it was forgotten already,
        then pass on its result, or report its error."""
        if self._tasks.get(key) is not task:
            return
        del self._tasks[key]
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            context = {"message": "A keyed job failed", "exception": error, "task": task}
            task.get_loop().call_exception_handler(context)
            return
        self._on_ended(key, task.result())
