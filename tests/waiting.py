"""Waiting in a test for something to come true, for a while at most, so that a regression fails
the test rather than hanging it."""

import asyncio
import time
from collections.abc import Awaitable, Callable


async def eventually(
    condition: Callable[[], object], *, timeout: float = 5, poll: float = 0.01
) -> None:
    """Return once ``condition`` holds, looking again every ``poll`` seconds, or on every turn of
    the event loop for 0; raises :class:`TimeoutError` if it doesn't within ``timeout`` seconds.
    Looking needs no task of its own, so it returns without yielding if it already holds."""
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(poll)


async def eventually_awaited(
    condition: Callable[[], Awaitable[object]], *, timeout: float = 5, poll: float = 0.01
) -> None:
    """Return once what ``condition`` gives, awaited, holds, looking again every ``poll``
    seconds; raises :class:`TimeoutError` if it doesn't within ``timeout`` seconds."""
    async with asyncio.timeout(timeout):
        while not await condition():
            await asyncio.sleep(poll)


async def never_awaited(
    condition: Callable[[], Awaitable[object]], *, window: float, poll: float = 0.01
) -> None:
    """Return once what ``condition`` gives, awaited, hasn't held for ``window`` seconds,
    looking at least once and again every ``poll`` seconds; raises :class:`AssertionError` the
    first time it holds."""
    deadline = asyncio.get_running_loop().time() + window
    while True:
        if await condition():
            raise AssertionError(f"Came true within {window} s")
        if asyncio.get_running_loop().time() >= deadline:
            return
        await asyncio.sleep(poll)


def eventually_sync(
    condition: Callable[[], object], *, timeout: float = 5, poll: float = 0.01
) -> None:
    """Return once ``condition`` holds, blocking the thread and looking again every ``poll``
    seconds, for a test with no event loop; raises :class:`TimeoutError` if it doesn't within
    ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Still not so after {timeout} s")
        time.sleep(poll)


async def pause_for(seconds: float, *, why: str) -> None:
    """Sleep ``seconds`` on the event loop, for a test that can't wait on a condition; ``why``
    says why, for the reader and the contract that asks for it."""
    await asyncio.sleep(seconds)


def block_for(seconds: float, *, why: str) -> None:
    """Block the thread for ``seconds``, for a test that can't wait on a condition; ``why`` says
    why, for the reader and the contract that asks for it."""
    time.sleep(seconds)


async def take_a_while() -> None:
    """Let other tasks run once, as a fake's real counterpart does while it waits on I/O."""
    await asyncio.sleep(0)
