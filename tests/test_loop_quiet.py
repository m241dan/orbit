import asyncio
import socket
import threading
from collections.abc import Iterator

import pytest

from orbit.execution import ignore_change
from tests.loop_quiet import quiet_within


@pytest.fixture
def released() -> Iterator[threading.Event]:
    release = threading.Event()
    yield release
    release.set()


async def test_an_idle_loop_goes_quiet_well_before_the_window_ends() -> None:
    async with asyncio.timeout(10):
        assert await quiet_within(5)


async def test_a_running_thread_the_test_started_waits_the_whole_window(
    released: threading.Event,
) -> None:
    thread = threading.Thread(target=released.wait)
    thread.start()
    try:
        assert not await quiet_within(0.05)
    finally:
        released.set()
        await asyncio.to_thread(thread.join, 5)


async def test_a_timer_due_within_the_window_runs_before_quiet() -> None:
    fired: list[str] = []
    asyncio.get_running_loop().call_later(0.05, fired.append, "timer")
    async with asyncio.timeout(10):
        assert await quiet_within(5)
    assert fired == ["timer"]


async def test_a_second_watched_fd_waits_the_whole_window() -> None:
    loop = asyncio.get_running_loop()
    left, right = socket.socketpair()
    loop.add_reader(left.fileno(), ignore_change)
    try:
        assert not await quiet_within(0.05)
    finally:
        loop.remove_reader(left.fileno())
        left.close()
        right.close()


async def test_a_busy_default_executor_job_waits_the_whole_window(
    released: threading.Event,
) -> None:
    job = asyncio.get_running_loop().run_in_executor(None, released.wait, 5)
    try:
        assert not await quiet_within(0.05)
    finally:
        released.set()
        await job
