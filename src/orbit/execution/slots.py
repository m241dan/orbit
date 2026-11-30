"""Slots shared by those who ask for them: a capped number, taken first come, first served, each
place in line belonging to a member of a group, and seats that take them for one member."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass


def _unwatched() -> None:
    """Note a change no one watches."""


@dataclass(eq=False)
class _Place:
    """A place in line, of the ``group``'s ``member``, ``granted`` a slot (true) or dropped
    (false), asked for by ``asker``, if anyone is named."""

    group: str
    member: str
    granted: asyncio.Future[bool]
    asker: str | None = None

    def at(self, group: str, member: str | None) -> bool:
        """Whether this is the ``group``'s ``member``'s place, or any of its members' if none
        is given."""
        return self.group == group and member in (None, self.member)


def _refuse(places: list[_Place]) -> None:
    """End the waits of ``places`` still waiting, without what they waited for."""
    for place in places:
        if not place.granted.done():
            place.granted.set_result(False)


class Slots:
    """``limit`` slots, or as many as asked for if it's 0, taken first come, first served: one
    asked for while every slot is taken, or while others wait, waits in line behind them, as
    it does while a holder waits to run alone or runs alone. ``changed`` is called whenever the
    line changes, so positions in it may have."""

    def __init__(self, limit: int = 0, changed: Callable[[], None] = _unwatched) -> None:
        self._limit = limit
        self.changed = changed
        self._taken = 0
        self._line: list[_Place] = []
        # The holders waiting to run alone, first the one running alone, if any.
        self._alone: list[_Place] = []

    @property
    def taken(self) -> int:
        """How many slots are taken."""
        return self._taken

    @property
    def waiting(self) -> int:
        """How many wait in line."""
        return len(self._line)

    @property
    def open(self) -> bool:
        """Whether one asking for a slot now takes it without waiting in line."""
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
        """Where each of the ``group``'s ``member``'s places waits in line, 1 next, with who
        asked for it, if anyone is named, in line's order."""
        places = enumerate(self._line, 1)
        return tuple((n, place.asker) for n, place in places if place.at(group, member))

    async def acquire(self, group: str, member: str, asker: str | None = None) -> bool:
        """Take a slot for the ``group``'s ``member``, asked for by ``asker``, if anyone is
        named, waiting in line for one; returns whether it took one, false if its place was
        dropped. Cancelled, it leaves the line, or gives back the slot it was just granted."""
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
        """Give back a slot taken, granting it to the next in line, if any."""
        self._taken -= 1
        self._settle_alone()
        self._grant()

    @asynccontextmanager
    async def alone(self, group: str, member: str) -> AsyncIterator[None]:
        """Run the block, of a holder of a slot, the ``group``'s ``member``, once it's the only
        one holding a slot, keeping its own: no slot is granted from the call until the block
        ends, and holders waiting to run alone themselves go one at a time, in the order they
        asked. A wait dropped, as :meth:`drop` drops it, ends cancelled, running nothing."""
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
        """Drop the places in line of the ``group``'s ``member``, or of its every one if none
        is given, so they take no slot, and their waits to run alone."""
        dropped = [place for place in self._line if place.at(group, member)]
        for place in dropped:
            self._line.remove(place)
        _refuse(dropped)
        self._drop_alone(group, member)
        if dropped:
            self.changed()

    def _drop_alone(self, group: str, member: str | None) -> None:
        """Drop the waits to run alone of the ``group``'s ``member``, or of its every one if
        none is given."""
        _refuse([place for place in self._alone if place.at(group, member)])

    @property
    def _free(self) -> bool:
        return not self._alone and (self._limit == 0 or self._taken < self._limit)

    def _settle_alone(self) -> None:
        """Let the first holder waiting to run alone run, once every slot taken is held by
        those waiting to run alone."""
        if not self._alone or self._taken > len(self._alone):
            return
        first = self._alone[0]
        if not first.granted.done():
            first.granted.set_result(True)

    def _grant(self) -> None:
        """Grant the free slots to those first in line, passing over those whose wait was
        cancelled but who haven't left the line yet."""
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
        """``place``'s wait was cancelled: it leaves the line, or, granted a slot meanwhile,
        gives it back."""
        if place in self._line:
            self._line.remove(place)
            self.changed()
        elif not place.granted.cancelled() and place.granted.result():
            self.release()


@dataclass(frozen=True)
class Seat:
    """A seat at the slots ``slots`` gives, for the group ``group``'s member ``member`` says,
    which may say another from one call to the next."""

    slots: Callable[[], Slots]
    group: str
    member: Callable[[], str]

    async def acquire(self, asker: str | None = None) -> bool:
        """Take a slot asked for by ``asker``, if anyone is named, as :meth:`Slots.acquire`
        does."""
        return await self.slots().acquire(self.group, self.member(), asker)

    def release(self) -> None:
        """Give back a slot taken."""
        self.slots().release()

    @asynccontextmanager
    async def hold(self, asker: str | None = None) -> AsyncIterator[None]:
        """Hold a slot for the block, asked for by ``asker``, if anyone is named, waiting in
        line for one first, and give it back however the block ends. A place dropped from the
        line ends the wait cancelled, running nothing."""
        if not await self.acquire(asker):
            raise asyncio.CancelledError
        try:
            yield
        finally:
            self.release()

    def alone(self) -> AbstractAsyncContextManager[None]:
        """Run a block, holding a slot, once no other holds one, as :meth:`Slots.alone` does."""
        return self.slots().alone(self.group, self.member())

    def drop(self) -> None:
        """Drop the member's places in line, and its waits to run alone, if it waits."""
        self.slots().drop(self.group, self.member())

    @property
    def busy(self) -> int:
        """How many slots are taken."""
        return self.slots().taken

    @property
    def position(self) -> int | None:
        """Where the member waits in line, 1 next; none if it doesn't."""
        return self.slots().position(self.group, self.member())

    @property
    def waiting(self) -> int:
        """How many wait in line."""
        return self.slots().waiting

    @property
    def open(self) -> bool:
        """Whether a slot taken now is taken without waiting in line."""
        return self.slots().open
