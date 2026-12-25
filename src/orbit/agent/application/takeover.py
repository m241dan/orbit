from dataclasses import dataclass
from datetime import timedelta
from enum import Enum, auto

from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import Publish, RepositoryLock
from orbit.agent.domain.ownership import LockAttempt, step_hold_off
from orbit.agent.domain.refusals import Refused
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import INVALID, OwnershipOffered

RETRY = timedelta(seconds=5)

DECLINED_RETRY = timedelta(minutes=5)

NO_OFFER = "No offer of the repository is open: another orbit still owns it."


@dataclass(frozen=True)
class RetryTimes:
    interval: timedelta = RETRY
    declined: timedelta = DECLINED_RETRY


DEFAULT_TIMES = RetryTimes()


class Decision(Enum):
    TAKE = auto()
    DECLINE = auto()


@dataclass(frozen=True)
class Owning:
    pass


@dataclass(frozen=True)
class Unwatched:
    pass


@dataclass(frozen=True)
class Watching:
    lock: RepositoryLock
    hold_off: timedelta = timedelta()


@dataclass(frozen=True)
class Offered:
    lock: RepositoryLock


type Ownership = Owning | Unwatched | Watching | Offered


def start_ownership(read_only: bool, lock: RepositoryLock | None) -> Ownership:
    if not read_only:
        return Owning()
    if lock is None:
        return Unwatched()
    return Watching(lock)


class Takeover:
    """After a declined offer, it offers the repository again only once another orbit has held the
    lock since, or after ``times.declined``. Without a ``lock``, or once owning, it never offers
    anything."""

    def __init__(
        self,
        read_only: bool,
        lock: RepositoryLock | None,
        publish: Publish,
        times: RetryTimes = DEFAULT_TIMES,
        sleep: Sleep = sleep_for,
    ) -> None:
        self._state = start_ownership(read_only, lock)
        self._publish = publish
        self._times = times
        self._sleep = sleep
        self._background = Background("ownership", publish)

    @property
    def read_only(self) -> bool:
        return not isinstance(self._state, Owning)

    @property
    def offered(self) -> bool:
        return isinstance(self._state, Offered)

    def start(self) -> None:
        if isinstance(self._state, Watching):
            self._background.start(self._watch())

    def answer(self, decision: Decision) -> None:
        """Settle the offer: keep the lock and own the repository on ``TAKE``, else let it go.
        Raises :class:`Refused` as ``invalid`` when no offer is open."""
        if not isinstance(self._state, Offered):
            raise Refused(INVALID, NO_OFFER)
        lock = self._state.lock
        if decision is Decision.TAKE:
            self._state = Owning()
            return
        lock.close()
        self._state = Watching(lock, self._times.declined)
        self._background.start(self._watch())

    async def close(self) -> None:
        await self._background.close()

    async def _watch(self) -> None:
        while isinstance(watching := self._state, Watching):
            await self._sleep(self._times.interval)
            self._state = await self._try_lock(watching)

    async def _try_lock(self, watching: Watching) -> Watching | Offered:
        attempt = _attempt(watching.lock)
        hold_off = step_hold_off(watching.hold_off, self._times.interval, attempt)
        if attempt is not LockAttempt.TAKEN:
            return Watching(watching.lock, hold_off)
        if hold_off > timedelta():
            watching.lock.close()
            return Watching(watching.lock, hold_off)
        await self._publish(OwnershipOffered())
        return Offered(watching.lock)


def _attempt(lock: RepositoryLock) -> LockAttempt:
    try:
        owner = lock.take()
    except OSError:
        return LockAttempt.FAILED
    return LockAttempt.TAKEN if owner is None else LockAttempt.HELD
