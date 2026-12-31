import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import timedelta

from orbit.agent.domain.deadlines import (
    Deadline,
    find_running_time_left,
    pause_deadline,
    resume_deadline,
    start_deadline,
)
from orbit.execution.racing import run_unless
from orbit.execution.sleeping import MonotonicClock, Sleep, read_monotonic_time, sleep_for


async def _await(awaitable: Awaitable[None]) -> None:
    await awaitable


@dataclass(frozen=True)
class DeadlineClock:
    """The monotonic clock a role's time limit is ``read`` off, so a step of the wall clock or a
    host suspend leaves it be, and the ``sleep`` it's waited out through."""

    read: MonotonicClock = read_monotonic_time
    sleep: Sleep = sleep_for


class TurnDeadline:
    """A role's limit of ``minutes`` on a run or a turn, read and waited out on ``clock``: it
    runs from :meth:`start` and is paused from :meth:`begin_wait` to :meth:`end_wait`, while a
    turn waits in the memory line, so :meth:`wait_out` ends once the limit is used up outside
    those waits, and never without a limit."""

    def __init__(self, minutes: float | None, clock: DeadlineClock) -> None:
        self._deadline = start_deadline(minutes)
        self._clock = clock.read
        self._sleep = clock.sleep
        self._changed = asyncio.Event()

    def start(self) -> None:
        self._replace(resume_deadline(self._deadline, self._clock()))

    def begin_wait(self) -> None:
        self._replace(pause_deadline(self._deadline, self._clock()))

    def end_wait(self) -> None:
        self.start()

    def _replace(self, deadline: Deadline) -> None:
        self._deadline = deadline
        self._changed.set()

    async def wait_out(self) -> None:
        while not await self._wait_while_left():
            pass

    async def _wait_while_left(self) -> bool:
        self._changed.clear()
        left = find_running_time_left(self._deadline, self._clock())
        if left is None:
            await self._changed.wait()
            return False
        if left == timedelta():
            return True
        await run_unless(_await(self._sleep(left)), self._changed.wait())
        return False
