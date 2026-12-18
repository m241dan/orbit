"""Fakes for the memory gate: free memory a test sets, and a clock whose sleeps end only as the
test moves it on."""

import asyncio
from datetime import timedelta

from orbit.agent.domain.memory import Memory, MemoryWait

GB = 10**9
"""The bytes in a GB, as the memory gate counts them."""


class FakeMemory:
    """Free memory of ``free`` bytes, or unknown if none, which a test changes; each read is
    counted in ``reads``."""

    def __init__(self, free: int | None) -> None:
        self.free = free
        self.reads = 0

    def read(self) -> Memory | None:
        """The free memory now."""
        self.reads += 1
        return None if self.free is None else Memory(bytes=self.free)


class MovedClock:
    """A clock standing at ``now``, from zero, whose sleeps end once the test moves it past
    their end; ``sleeping`` counts the sleeps under way, and ``slept`` notes each length asked
    for, in order."""

    def __init__(self) -> None:
        self.now = timedelta()
        self.sleeping = 0
        self.slept: list[timedelta] = []
        self._moved = asyncio.Event()

    async def sleep(self, duration: timedelta) -> None:
        """Wait until the clock has moved ``duration`` on from now."""
        end = self.now + duration
        self.slept.append(duration)
        self.sleeping += 1
        try:
            while self.now < end:
                moved = self._moved
                await moved.wait()
        finally:
            self.sleeping -= 1

    def move(self, duration: timedelta) -> None:
        """Move the clock on by ``duration``, waking the sleeps it takes past their end."""
        self.now += duration
        moved, self._moved = self._moved, asyncio.Event()
        moved.set()


def wait_in_bytes(task_id: str | None, free: int, needed: int) -> MemoryWait:
    """The wait of a run asked for by ``task_id`` while ``free`` bytes are free and it needs
    ``needed``."""
    return MemoryWait(task_id, Memory(bytes=free), Memory(bytes=needed))
