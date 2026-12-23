import asyncio
from collections.abc import Callable, Coroutine, KeysView
from functools import partial
from typing import Any

from orbit.execution.cancelling import stop_all

type OnEnded[K, T] = Callable[[K, T], None]


class KeyedJobs[K, T]:
    """Runs at most one job per key, forgotten as it ends; ``on_ended`` then hears its key and
    result unless it was cancelled or raised. A raised error goes to the event loop's exception
    handler. Once closed, it starts nothing."""

    def __init__(self, on_ended: OnEnded[K, T]) -> None:
        self._on_ended = on_ended
        self._tasks: dict[K, asyncio.Task[T]] = {}
        self._closed = False

    def __len__(self) -> int:
        return len(self._tasks)

    @property
    def running_keys(self) -> KeysView[K]:
        return self._tasks.keys()

    def is_running(self, key: K) -> bool:
        return key in self._tasks

    def start(self, key: K, work: Callable[[], Coroutine[Any, Any, T]]) -> bool:
        if self._closed or key in self._tasks:
            return False
        task = asyncio.create_task(work())
        self._tasks[key] = task
        task.add_done_callback(partial(self._end, key))
        return True

    def cancel(self, key: K) -> None:
        """Cancel the job under ``key`` and forget it at once, so a new one may start there and the
        old one's end passes nothing on."""
        task = self._tasks.pop(key, None)
        if task is not None:
            task.cancel()

    async def close(self) -> None:
        self._closed = True
        await stop_all(tuple(self._tasks.values()))

    def _end(self, key: K, task: asyncio.Task[T]) -> None:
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
