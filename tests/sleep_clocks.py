import asyncio
from datetime import timedelta

from orbit.agent.application.limit_pause import LimitPause
from tests.agent_fakes import START


class Clock:
    """A clock that sleeping moves on, at once."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[timedelta] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, duration: timedelta) -> None:
        self.slept.append(duration)
        self.now += duration.total_seconds()
        await asyncio.sleep(0)


class Waits:
    """The clock stands at :data:`START`, and each sleep, noted, lasts until released."""

    def __init__(self) -> None:
        self.slept: list[timedelta] = []
        self.release = asyncio.Event()

    async def sleep(self, duration: timedelta) -> None:
        self.slept.append(duration)
        await self.release.wait()

    @property
    def pause(self) -> LimitPause:
        return LimitPause(now=lambda: START, sleep=self.sleep)
