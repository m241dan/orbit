"""Racing: the next item of an async iterator, unless a pending future settles first, the read
that loses stopped."""

import asyncio
from collections.abc import AsyncIterator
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
