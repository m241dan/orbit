import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta

type Sleep = Callable[[timedelta], Awaitable[None]]

type MonotonicClock = Callable[[], timedelta]
"""The time since a fixed but arbitrary origin, on a clock that never steps back or jumps with
the wall clock."""


async def sleep_for(duration: timedelta) -> None:
    await asyncio.sleep(duration.total_seconds())


def read_monotonic_time() -> timedelta:
    return timedelta(seconds=time.monotonic())
