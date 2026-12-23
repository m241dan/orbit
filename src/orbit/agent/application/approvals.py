import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta

from orbit.agent.domain.approvals import expires_at
from orbit.execution.sleeping import Sleep, sleep_for


@dataclass(frozen=True)
class Held[R, T]:
    request: R
    held: timedelta
    work: T


def loop_time() -> float:
    return asyncio.get_running_loop().time()


@dataclass(frozen=True)
class Timer:
    clock: Callable[[], float] = loop_time
    sleep: Sleep = sleep_for


class Approvals[R, T]:
    """The requests held for approval; each still held after an hour with no frontend connected
    is passed to ``expire``, and until told otherwise no frontend is connected."""

    def __init__(
        self,
        post: Callable[[R], None],
        expire: Callable[[Held[R, T]], Awaitable[None]],
        timer: Timer,
        number: Callable[[R], int],
    ) -> None:
        self._post = post
        self._expire = expire
        self._clock = timer.clock
        self._sleep = timer.sleep
        self._number = number
        self._held_by_number: dict[int, Held[R, T]] = {}
        self._alone_since: timedelta | None = timedelta.min
        self._timer: asyncio.Task[None] | None = None
        self._stop_generation = 0
        self._paused = False

    @property
    def waiting(self) -> tuple[R, ...]:
        return tuple(held.request for held in self._held_by_number.values())

    def hold(self, request: R, work: T) -> None:
        self._held_by_number[self._number(request)] = Held(request, self._now(), work)
        self._post(request)
        self._arm()

    def take(self, number: int) -> Held[R, T] | None:
        held = self._held_by_number.pop(number, None)
        self._arm()
        return held

    def take_where(self, test: Callable[[R], bool]) -> list[Held[R, T]]:
        taken = [held for held in self._held_by_number.values() if test(held.request)]
        for held in taken:
            del self._held_by_number[self._number(held.request)]
        self._arm()
        return taken

    def note_viewers(self, count: int) -> None:
        if count:
            self._alone_since = None
        elif self._alone_since is None:
            self._alone_since = self._now()
        self._arm()

    def clear(self) -> None:
        self._held_by_number = {}
        self.stop()

    def stop(self) -> None:
        """Stop timing the requests held, until one is next held or frontends come or go."""
        self._stop_generation += 1
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def pause(self) -> None:
        """Stop timing the requests held, even as requests are held or decided, until
        :meth:`unpause`."""
        self._paused = True
        self.stop()

    def unpause(self) -> None:
        self._paused = False
        self._arm()

    def _arm(self) -> None:
        self.stop()
        if self._paused:
            return
        due = [expires_at(held.held, self._alone_since) for held in self._held_by_number.values()]
        times = [time for time in due if time is not None]
        if times:
            self._timer = asyncio.get_running_loop().create_task(self._expiring(min(times)))

    async def _expiring(self, due: timedelta) -> None:
        await self._sleep(max(timedelta(), due - self._now()))
        self._timer = None
        timing = self._stop_generation
        try:
            while timing == self._stop_generation and (held := self._next_due(self._now())):
                await self._expire(held)
        finally:
            if timing == self._stop_generation:
                self._arm()

    def _now(self) -> timedelta:
        return timedelta(seconds=self._clock())

    def _next_due(self, now: timedelta) -> Held[R, T] | None:
        due = [number for number, held in self._held_by_number.items() if self._expires(held, now)]
        return self._held_by_number.pop(due[0]) if due else None

    def _expires(self, held: Held[R, T], now: timedelta) -> bool:
        ends = expires_at(held.held, self._alone_since)
        return ends is not None and ends <= now
