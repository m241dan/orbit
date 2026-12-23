import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta

type Sleep = Callable[[timedelta], Awaitable[None]]


async def sleep_for(duration: timedelta) -> None:
    await asyncio.sleep(duration.total_seconds())
