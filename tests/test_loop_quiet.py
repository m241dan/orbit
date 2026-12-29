import asyncio
import queue
import socket
import threading
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from orbit.execution import ignore_change
from tests.loop_quiet import quiet_within
from tests.waiting import pause_for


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


async def _step_then_wait(steps: int, finished: list[str]) -> None:
    for _ in range(steps):
        await asyncio.sleep(0)
    await pause_for(0.01, why="a timer the task waits on, out of the loop's ready queue")
    finished.append("task")


async def test_a_running_task_finishes_before_quiet() -> None:
    finished: list[str] = []
    task = asyncio.create_task(_step_then_wait(20, finished))
    async with asyncio.timeout(10):
        assert await quiet_within(5)
    assert finished == ["task"]
    await task


async def test_an_executor_without_threads_to_read_waits_the_whole_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patched:
        patched.setattr(asyncio.get_running_loop(), "_default_executor", object())
        assert not await quiet_within(0.05)


async def test_a_loop_without_a_default_executor_to_read_waits_the_whole_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patched:
        patched.delattr(asyncio.get_running_loop(), "_default_executor")
        assert not await quiet_within(0.05)


async def test_queued_executor_work_waits_the_whole_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work: queue.SimpleQueue[str] = queue.SimpleQueue()
    work.put("job")
    executor = SimpleNamespace(
        _threads=(), _idle_semaphore=threading.Semaphore(0), _work_queue=work
    )
    with monkeypatch.context() as patched:
        patched.setattr(asyncio.get_running_loop(), "_default_executor", executor)
        assert not await quiet_within(0.05)
