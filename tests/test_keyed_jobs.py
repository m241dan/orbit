"""Keyed jobs: at most one task per key, each forgotten as it ends, its result passed on unless
it was cancelled, and all stopped on close."""

import asyncio
from typing import Any

from orbit.execution.keyed_jobs import KeyedJobs


class Ends:
    """An on-ended callback that records the keys and results passed to it."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, int]] = []

    def __call__(self, key: str, result: int) -> None:
        self.seen.append((key, result))


class Job:
    """A job that, once started, waits for ``gate`` and returns ``result``, or raises ``error``
    when given one."""

    def __init__(self, result: int = 0, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.gate = asyncio.Event()
        self.runs = 0
        self.stopped = False

    async def __call__(self) -> int:
        self.runs += 1
        try:
            await self.gate.wait()
        finally:
            self.stopped = True
        if self.error is not None:
            raise self.error
        return self.result


async def settle() -> None:
    """Let the tasks ready to run, and their done callbacks, run."""
    for _ in range(3):
        await asyncio.sleep(0)


def keyed_jobs() -> tuple[KeyedJobs[str, int], Ends]:
    ends = Ends()
    return KeyedJobs(ends), ends


async def test_a_started_job_runs_under_its_key() -> None:
    jobs, _ = keyed_jobs()
    job = Job()

    assert jobs.start("a", job)
    await settle()

    assert jobs.is_running("a") and set(jobs.running_keys) == {"a"} and len(jobs) == 1
    assert job.runs == 1
    await jobs.close()


async def test_a_second_start_under_a_running_key_does_nothing() -> None:
    jobs, _ = keyed_jobs()
    first, second = Job(), Job()
    jobs.start("a", first)

    assert not jobs.start("a", second)
    await settle()

    assert first.runs == 1 and second.runs == 0
    await jobs.close()


async def test_the_key_is_forgotten_and_the_result_passed_on_when_the_job_ends() -> None:
    jobs, ends = keyed_jobs()
    job = Job(result=7)
    jobs.start("a", job)
    await settle()

    job.gate.set()
    await settle()

    assert not jobs.is_running("a") and ends.seen == [("a", 7)]
    assert jobs.start("a", Job())
    await jobs.close()


async def test_a_job_cancelled_under_its_key_is_forgotten_at_once_and_passes_nothing_on() -> None:
    jobs, ends = keyed_jobs()
    old, new = Job(result=1), Job(result=2)
    jobs.start("a", old)
    await settle()

    jobs.cancel("a")
    assert not jobs.is_running("a")
    jobs.start("a", new)
    await settle()

    assert jobs.is_running("a") and ends.seen == []
    new.gate.set()
    await settle()
    assert ends.seen == [("a", 2)]


async def test_cancelling_a_key_with_no_job_does_nothing() -> None:
    jobs, ends = keyed_jobs()

    jobs.cancel("a")

    assert not jobs.is_running("a") and ends.seen == []


async def test_close_stops_every_job_and_passes_nothing_on() -> None:
    jobs, ends = keyed_jobs()
    first, second = Job(), Job()
    jobs.start("a", first)
    jobs.start("b", second)
    await settle()

    await jobs.close()

    assert not jobs and set(jobs.running_keys) == set() and ends.seen == []
    assert first.stopped and second.stopped


async def test_nothing_starts_once_closed() -> None:
    jobs, _ = keyed_jobs()
    job = Job()
    await jobs.close()

    assert not jobs.start("a", job)
    await settle()

    assert job.runs == 0 and not jobs.is_running("a")


async def test_a_job_that_raises_is_forgotten_and_reported_to_the_loop_not_passed_on() -> None:
    jobs, ends = keyed_jobs()
    error = ValueError("bug")
    job = Job(error=error)
    reported: list[dict[str, Any]] = []
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _, context: reported.append(context))
    jobs.start("a", job)
    await settle()

    job.gate.set()
    await settle()

    loop.set_exception_handler(None)
    assert not jobs.is_running("a") and ends.seen == []
    assert [context["exception"] for context in reported] == [error]
