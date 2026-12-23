import asyncio
import contextlib
from collections.abc import Coroutine, Iterable
from typing import Any


def cancelling() -> bool:
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def stop(task: asyncio.Task[Any]) -> None:
    """Cancel ``task`` and wait for it to end; cancelled meanwhile, this is cancelled once it
    has."""
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        if cancelling():
            raise


async def stop_all(tasks: Iterable[asyncio.Task[Any]]) -> None:
    """Cancel ``tasks`` and wait for them all to end, raising none of their outcomes; cancelled
    meanwhile, this cancels them again and is cancelled once they have ended."""
    stopping = list(tasks)
    for task in stopping:
        task.cancel()
    await asyncio.gather(*stopping, return_exceptions=True)


async def cancel_and_wait(task: asyncio.Future[Any]) -> None:
    """Cancel ``task`` and wait until it's done, leaving its outcome on it for the caller to
    read. Cancelled meanwhile, this is cancelled at once, leaving ``task`` to end."""
    task.cancel()
    await asyncio.wait({task})


async def shielded[T](future: asyncio.Future[T]) -> T:
    """The result of ``future``, which cancelling this doesn't cancel. Cancelled, this waits for
    ``future`` to finish, then raises ``CancelledError``, leaving its outcome to the caller."""
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        while not future.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait([future])
        raise


async def waited_out[T](work: Coroutine[Any, Any, T]) -> T:
    """The result of ``work``, run as a task that cancelling this doesn't cancel. Cancelled, this
    waits for ``work`` to finish, then is cancelled itself."""
    return await shielded(asyncio.ensure_future(work))
