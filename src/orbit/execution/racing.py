import asyncio
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from orbit.execution.cancelling import stop


async def _read_next[T](items: AsyncIterator[T]) -> T | None:
    return await anext(items, None)


async def read_next_before[T](items: AsyncIterator[T], pending: asyncio.Future[Any]) -> T | None:
    """The next of ``items``, or ``None`` once they end or ``pending`` has settled with none already
    queued. The read is stopped when it loses, and when this is cancelled."""
    next_item = asyncio.ensure_future(_read_next(items))
    try:
        await asyncio.wait({next_item, pending}, return_when=asyncio.FIRST_COMPLETED)
        if not next_item.done():
            await asyncio.sleep(0)
        return next_item.result() if next_item.done() else None
    finally:
        if not next_item.done():
            await stop(next_item)


@dataclass(frozen=True)
class Finished[T]:
    result: T


@dataclass(frozen=True)
class Interrupted:
    pass


type Raced[T] = Finished[T] | Interrupted


async def run_unless[T](
    work: Coroutine[Any, Any, T], interrupt: Coroutine[Any, Any, Any]
) -> Raced[T]:
    """The result of ``work``, unless ``interrupt`` ends first; the loser is stopped, and when this
    is cancelled both are, the cancellation going on once they have. Should both end in the same
    step, ``work`` wins."""
    working = asyncio.create_task(work)
    interrupting = asyncio.create_task(interrupt)
    try:
        await asyncio.wait({working, interrupting}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        try:
            await stop(interrupting)
        finally:
            await stop(working)
    return Interrupted() if working.cancelled() else Finished(working.result())


async def _expire_after(timeout: asyncio.Timeout, interrupt: Coroutine[Any, Any, Any]) -> None:
    await interrupt
    timeout.reschedule(asyncio.get_running_loop().time())


@asynccontextmanager
async def expire_when(interrupt: Coroutine[Any, Any, Any]) -> AsyncIterator[asyncio.Timeout]:
    """A timeout around the block that expires once ``interrupt`` ends, the block then raising
    :class:`TimeoutError` as :func:`asyncio.timeout`'s does; ``interrupt`` is stopped once the
    block ends, however it ends."""
    async with asyncio.timeout(None) as timeout:
        expiring = asyncio.create_task(_expire_after(timeout, interrupt), eager_start=True)
        try:
            yield timeout
        finally:
            await stop(expiring)
