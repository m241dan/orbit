import asyncio
from datetime import timedelta


class Naps:
    """Sleeps that each end on the event loop's next turn, every length of time asked for noted
    in ``slept``, in order."""

    def __init__(self) -> None:
        self.slept: list[timedelta] = []

    async def sleep(self, duration: timedelta) -> None:
        self.slept.append(duration)
        await asyncio.sleep(0)
