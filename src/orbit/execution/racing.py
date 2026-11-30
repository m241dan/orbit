"""Racing: the next item of an async iterator, unless a pending future settles first, and work
run unless other work ends first, the one that loses stopped."""

import asyncio
from collections.abc import AsyncIterator, Coroutine
from dataclasses import dataclass
from typing import Any

from orbit.execution.cancelling import stop


async def _read_next[T](items: AsyncIterator[T]) -> T | None:
    """The next of ``items``, or ``None`` once they end."""
    return await anext(items, None)


async def read_next_before[T](items: AsyncIterator[T], pending: asyncio.Future[Any]) -> T | None:
    """The next of ``items``, or ``None`` once they end or ``pending`` has settled with none
    already queued. The read is stopped when it loses, and when this is cancelled."""
    next_item = asyncio.ensure_future(_read_next(items))
    try:
        await asyncio.wait({next_item, pending}, return_when=asyncio.FIRST_COMPLETED)
        if not next_item.done():
            # An item queued before ``pending`` settled comes through in one step.
            await asyncio.sleep(0)
        return next_item.result() if next_item.done() else None
    finally:
        if not next_item.done():
            await stop(next_item)


@dataclass(frozen=True)
class Finished[T]:
    """Work that ended first, with its ``result``."""

    result: T


@dataclass(frozen=True)
class Interrupted:
    """Work stopped because the work raced against it ended first."""


type Raced[T] = Finished[T] | Interrupted
"""How work raced against other work ended: first, or stopped by the other."""


async def run_unless[T](
    work: Coroutine[Any, Any, T], interrupt: Coroutine[Any, Any, Any]
) -> Raced[T]:
    """``work``'s result, unless ``interrupt`` ends first, each run as a task of its own; the one
    still running once the other has ended is stopped, and when this is cancelled both are, the
    cancellation going on once they have. Should both end in the same step, ``work`` wins. An
    error either raises goes on to the caller."""
    working = asyncio.create_task(work)
    interrupting = asyncio.create_task(interrupt)
    try:
        await asyncio.wait({working, interrupting}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        try:
            await stop(interrupting)
        finally:
            # Cancelled from outside, the first stop raises; the work is stopped all the same.
            await stop(working)
    return Interrupted() if working.cancelled() else Finished(working.result())
