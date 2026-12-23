import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

from orbit.execution import ignore_change


@dataclass(eq=False)
class _Place:
    group: str
    member: str
    granted: asyncio.Future[bool]
    asker: str | None = None

    def at(self, group: str, member: str | None) -> bool:
        return self.group == group and member in (None, self.member)


def _refuse(places: list[_Place]) -> None:
    for place in places:
        if not place.granted.done():
            place.granted.set_result(False)


class Slots:
    """``limit`` slots, or as many as asked for if it's 0, taken first come, first served.
    ``changed`` is called whenever the line changes, so positions in it may have."""

    def __init__(self, limit: int = 0, changed: Callable[[], None] = ignore_change) -> None:
        self._limit = limit
        self.changed = changed
        self._taken = 0
        self._line: list[_Place] = []
        self._alone: list[_Place] = []

    @property
    def taken(self) -> int:
        return self._taken

    @property
    def waiting(self) -> int:
        return len(self._line)

    @property
    def open(self) -> bool:
        return not self._line and self._free

    def cap(self, limit: int) -> None:
        """Have ``limit`` slots from now on, or as many as asked for if it's 0, granting those
        waiting any that are free."""
        self._limit = limit
        self._grant()

    def position(self, group: str, member: str) -> int | None:
        """Where the ``group``'s ``member`` waits in line, 1 next; none if it doesn't."""
        places = enumerate(self._line, 1)
        return next((n for n, place in places if place.at(group, member)), None)

    def find_askers(self, group: str, member: str) -> tuple[tuple[int, str | None], ...]:
        places = enumerate(self._line, 1)
        return tuple((n, place.asker) for n, place in places if place.at(group, member))

    async def acquire(self, group: str, member: str, asker: str | None = None) -> bool:
        """Take a slot for the ``group``'s ``member``, waiting in line for one; returns false if its
        place was dropped. Cancelled, it leaves the line, or gives back the slot it was just
        granted."""
        if self.open:
            self._taken += 1
            return True
        granted = asyncio.get_running_loop().create_future()
        place = _Place(group, member, granted, asker)
        self._line.append(place)
        self.changed()
        try:
            return await place.granted
        except asyncio.CancelledError:
            self._left(place)
            raise

    def release(self) -> None:
        self._taken -= 1
        self._settle_alone()
        self._grant()

    @asynccontextmanager
    async def alone(self, group: str, member: str) -> AsyncIterator[None]:
        """Run the block, of a holder of a slot, once it's the only holder: no slot is granted until
        the block ends, and holders waiting to run alone go one at a time. A wait dropped by
        :meth:`drop` ends cancelled, running nothing."""
        place = _Place(group, member, asyncio.get_running_loop().create_future())
        self._alone.append(place)
        self._settle_alone()
        try:
            if not await place.granted:
                raise asyncio.CancelledError
            yield
        finally:
            self._alone.remove(place)
            self._settle_alone()
            self._grant()

    def drop(self, group: str, member: str | None = None) -> None:
        """Drop the places in line of the ``group``'s ``member``, or of its every one if none is
        given, and their waits to run alone."""
        dropped = [place for place in self._line if place.at(group, member)]
        for place in dropped:
            self._line.remove(place)
        _refuse(dropped)
        self._drop_alone(group, member)
        if dropped:
            self.changed()

    def _drop_alone(self, group: str, member: str | None) -> None:
        _refuse([place for place in self._alone if place.at(group, member)])

    @property
    def _free(self) -> bool:
        return not self._alone and (self._limit == 0 or self._taken < self._limit)

    def _settle_alone(self) -> None:
        if not self._alone or self._taken > len(self._alone):
            return
        first = self._alone[0]
        if not first.granted.done():
            first.granted.set_result(True)

    def _grant(self) -> None:
        moved = False
        while self._line and self._free:
            place = self._line.pop(0)
            moved = True
            if not place.granted.done():
                place.granted.set_result(True)
                self._taken += 1
        if moved:
            self.changed()

    def _left(self, place: _Place) -> None:
        if place in self._line:
            self._line.remove(place)
            self.changed()
        elif not place.granted.cancelled() and place.granted.result():
            self.release()


@dataclass(frozen=True)
class Seat:
    """A seat at the slots ``slots`` gives, for the member of ``group`` that ``member`` says, which
    may say another from one call to the next."""

    slots: Callable[[], Slots]
    group: str
    member: Callable[[], str]

    async def acquire(self, asker: str | None = None) -> bool:
        return await self.slots().acquire(self.group, self.member(), asker)

    def release(self) -> None:
        self.slots().release()

    @asynccontextmanager
    async def hold(self, asker: str | None = None) -> AsyncIterator[None]:
        """Hold a slot for the block, waiting in line for one first, and give it back however the
        block ends. A place dropped from the line ends the wait cancelled, running nothing."""
        if not await self.acquire(asker):
            raise asyncio.CancelledError
        try:
            yield
        finally:
            self.release()

    def alone(self) -> AbstractAsyncContextManager[None]:
        return self.slots().alone(self.group, self.member())

    def drop(self) -> None:
        self.slots().drop(self.group, self.member())

    @property
    def busy(self) -> int:
        return self.slots().taken

    @property
    def position(self) -> int | None:
        """Where the member waits in line, 1 next; none if it doesn't."""
        return self.slots().position(self.group, self.member())

    @property
    def waiting(self) -> int:
        return self.slots().waiting

    @property
    def open(self) -> bool:
        return self.slots().open
