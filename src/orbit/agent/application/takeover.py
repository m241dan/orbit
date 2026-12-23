from dataclasses import dataclass
from datetime import timedelta
from enum import Enum, auto

from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import Publish, RepositoryLock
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
        self._read_only = read_only
        self._lock = lock if read_only else None
        self._publish = publish
        self._times = times
        self._sleep = sleep
        self._background = Background("ownership", publish)
        self._offered = False

    @property
    def read_only(self) -> bool:
        return self._read_only

    @property
    def offered(self) -> bool:
        return self._offered

    def start(self) -> None:
        if self._lock is not None:
            self._background.start(self._retry())

    def answer(self, take: bool) -> None:
        """Settle the offer: keep the lock and own the repository if ``take``, else let it go.
        Raises :class:`Refused` as ``invalid`` when no offer is open."""
        if not self._offered:
            raise Refused(INVALID, NO_OFFER)
        self._offered = False
        if take:
            self._read_only = False
            return
        assert self._lock is not None
        self._lock.close()
        self._background.start(self._retry(self._times.declined))

    async def close(self) -> None:
        await self._background.close()

    async def _retry(self, hold_off: timedelta = timedelta()) -> None:
        assert self._lock is not None
        interval = self._times.interval
        left = hold_off
        while True:
            await self._sleep(interval)
            left -= interval
            attempt = _attempt(self._lock)
            if attempt is _Attempt.HELD:
                left = timedelta()
            elif attempt is _Attempt.TAKEN:
                if left <= timedelta():
                    break
                self._lock.close()
        await self._publish(OwnershipOffered())
        self._offered = True


class _Attempt(Enum):
    TAKEN = auto()
    HELD = auto()
    FAILED = auto()


def _attempt(lock: RepositoryLock) -> _Attempt:
    try:
        owner = lock.take()
    except OSError:
        return _Attempt.FAILED
    return _Attempt.TAKEN if owner is None else _Attempt.HELD
