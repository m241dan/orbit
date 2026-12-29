import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress


async def eventually(
    condition: Callable[[], object], *, timeout: float = 5, poll: float = 0.01
) -> None:
    """Return once ``condition`` holds, looking again every ``poll`` seconds, or on every turn of
    the event loop for 0, and without yielding if it already holds; raises :class:`TimeoutError` if
    it doesn't within ``timeout`` seconds."""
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
    await asyncio.sleep(0)


async def take_turns(count: int = 5) -> None:
    """Give the event loop ``count`` turns, for whatever is ready to run to go as far as it can."""
    for _ in range(count):
        await asyncio.sleep(0)


async def await_ended(turn: asyncio.Task[object] | None) -> None:
    """Wait until ``turn`` is done and its done-callbacks have run."""
    assert turn is not None
    with suppress(BaseException):
        await turn
    await asyncio.sleep(0)
