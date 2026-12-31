import asyncio
from datetime import timedelta

from orbit.execution.sleeping import read_monotonic_time, sleep_for


async def test_sleeping_for_a_duration_waits_at_least_that_long() -> None:
    loop = asyncio.get_running_loop()
    start = loop.time()
    await sleep_for(timedelta(milliseconds=20))
    assert loop.time() - start >= 0.02


async def test_the_monotonic_time_moves_on_with_the_loops_clock() -> None:
    start = read_monotonic_time()
    await sleep_for(timedelta(milliseconds=20))
    assert read_monotonic_time() - start >= timedelta(milliseconds=20)
