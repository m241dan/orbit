from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo

from orbit.agent.application.failures import ReportedOnce
from orbit.agent.application.kept_value import KeptValue
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import Publish, SessionStore
from orbit.agent.application.storage_halt import Halting
from orbit.agent.application.tasks import read_utc_clock
from orbit.agent.domain.schedules import (
    Firing,
    ScheduleTimes,
    TimesRead,
    decide_opening_firing,
    decide_wake_firing,
    measure_wait,
)
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import INTERNAL

FireScheduled = Callable[[tuple[str, ...]], Awaitable[None]]


@dataclass(frozen=True)
class ScheduleClock:
    now: Callable[[], datetime] = read_utc_clock
    sleep: Sleep = sleep_for
    zone: tzinfo = UTC


class FiredTimes:
    """A failing read is reported, and a failing save halts the session, the times last asked to be
    saved saved when the halt is retried. Nothing is saved while it's halted, nor before a read of
    the times kept has worked, so a failed read never loses them."""

    def __init__(self, store: SessionStore, halt: Halting, publish: Publish) -> None:
        self._store = store
        self._reads = ReportedOnce(publish, INTERNAL)
        self.kept: KeptValue[Mapping[str, datetime]] = KeptValue(
            FailedWrite.FIRED_TIMES, store.save_fired_times, halt
        )

    async def load(self) -> Mapping[str, datetime] | None:
        """The times kept; ``None`` when they can't be read, the first such failure since a read
        worked reported."""
        read = await self._reads.value(self._store.load_fired_times())
        if read is not None:
            self.kept.mark_saved(read)
        return read

    async def save(self, fired: Mapping[str, datetime]) -> None:
        await self.kept.save(fired)


@dataclass(frozen=True)
class ScheduleParts:
    times: FiredTimes
    clock: ScheduleClock
    fire: FireScheduled
    publish: Publish


class Schedules:
    """A trigger first seen fires at its next time, and one come due several times unseen, as while
    the machine slept, fires once. When the times kept can't be read, each trigger is first seen and
    nothing is kept until a later wake reads them."""

    def __init__(self, parts: ScheduleParts) -> None:
        self._parts = parts
        self._background = Background("schedules", parts.publish)
        self._times: ScheduleTimes = TimesRead({})

    @property
    def times(self) -> FiredTimes:
        return self._parts.times

    @property
    def running(self) -> bool:
        return self._background.running

    def start(self, crons: Mapping[str, str]) -> None:
        if crons:
            self._background.start(self._run(dict(crons)))

    async def close(self) -> None:
        """Stop firing the triggers for good, waiting for a firing under way to end."""
        await self._background.close()

    async def _run(self, crons: Mapping[str, str]) -> None:
        await self._open(crons)
        while True:
            await self._wake(crons)

    async def _open(self, crons: Mapping[str, str]) -> None:
        kept = await self._parts.times.load()
        clock = self._parts.clock
        await self._fire(decide_opening_firing(crons, kept, clock.now(), clock.zone))

    async def _wake(self, crons: Mapping[str, str]) -> None:
        clock = self._parts.clock
        wait = measure_wait(crons, self._times.fired, clock.now(), clock.zone)
        await clock.sleep(wait)
        kept = await self._read_unread()
        now = clock.now()
        await self._fire(decide_wake_firing(crons, self._times, kept, now, clock.zone))

    async def _read_unread(self) -> Mapping[str, datetime] | None:
        if isinstance(self._times, TimesRead):
            return None
        return await self._parts.times.load()

    async def _fire(self, firing: Firing) -> None:
        self._times = firing.times
        if firing.due:
            await self._parts.fire(firing.due)
        if isinstance(firing.times, TimesRead):
            await self._parts.times.save(firing.times.fired)
