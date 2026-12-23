import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from orbit.execution import ignore_change
from orbit.execution.cancelling import stop

type OnCrash = Callable[[Exception], Awaitable[None]]

type StartTask = Callable[[Coroutine[Any, Any, None]], asyncio.Task[None]]


class Background:
    """Runs one piece of work at a time. A failure that escapes it is passed once to
    ``on_crash`` and never raised; ``start_task`` makes the work's task, in the context the
    caller chooses. Once closed, it starts nothing."""

    def __init__(self, on_crash: OnCrash, start_task: StartTask = asyncio.create_task) -> None:
        self._on_crash = on_crash
        self._start_task = start_task
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self.ended: Callable[[], None] = ignore_change

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, work: Coroutine[Any, Any, object]) -> bool:
        """Run ``work``, unless earlier work still runs or this is closed: then close it. Returns
        whether ``work`` was started."""
        if self._closed or self.running:
            work.close()
            return False
        self._task = self._start_task(self._guarded(work))
        self._task.add_done_callback(lambda _: work.close())
        self._task.add_done_callback(lambda _: self.ended())
        return True

    def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()

    async def stop(self) -> None:
        """Cancel the work and wait for it to stop; cancelled meanwhile, this is cancelled once
        it has."""
        if self._task is not None:
            await stop(self._task)

    async def close(self) -> None:
        self._closed = True
        await self.stop()

    async def _guarded(self, work: Coroutine[Any, Any, object]) -> None:
        try:
            await work
        except Exception as exc:
            await self._on_crash(exc)
