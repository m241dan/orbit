"""The gate on containers' memory limits, across the workspaces a control plane serves, while
habitats are enabled: a turn's or a check run's container starts only while what the runner can
give, less the limits of the containers started and not yet removed, is at least its own limit,
the others waiting, first come, first served, with no timeout, their sessions saying how much is
free of the limits held and how much they need."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.ports import FindCapacity, RuntimeFailed
from orbit.agent.domain.memory import MemoryWait, convert_megabytes, count_passing
from orbit.tracing import SpanEventName, current_span

HoldMemory = Callable[[int | None], AbstractAsyncContextManager[None]]
"""Holds a container's memory limit, in MB, or none for no limit, for a block, waiting for it
first, as :meth:`ContainerMemory.hold` does for one run."""


def _note_nothing() -> None:
    """Note a change no one watches."""


@asynccontextmanager
async def hold_nothing(megabytes: int | None) -> AsyncIterator[None]:
    """Run the block at once, holding none of ``megabytes``: where no gate counts limits."""
    yield


@dataclass(frozen=True, eq=False)
class _Waiter:
    """A container of the ``group``'s ``member`` waiting to hold ``megabytes`` MB, asked for by
    ``asker``, if anyone is named, let through, its limit held, once ``passed`` is set."""

    group: str
    member: str
    asker: str | None
    megabytes: int
    passed: asyncio.Event


class ContainerMemory:
    """A gate that lets a container start while what ``find_capacity`` says the runner can give,
    less the limits held, is at least its limit, as
    :func:`~orbit.agent.domain.memory.count_passing` says, and holds the others in one line,
    first come, first served; without ``find_capacity``, as with habitats off, every container
    passes. The capacity is found at the first hold, and again at the next while it couldn't
    be, every container passing meanwhile. ``changed`` is called whenever a container starts
    or stops waiting, or the memory the waiting are shown free changes."""

    def __init__(
        self, find_capacity: FindCapacity | None = None, changed: Callable[[], None] = _note_nothing
    ) -> None:
        self._find_capacity = find_capacity
        self.changed = changed
        self._capacity: int | None = None
        self._finding = asyncio.Lock()
        self._reserved = 0
        self._line: list[_Waiter] = []

    def find_waits(self, group: str, member: str) -> tuple[MemoryWait, ...]:
        """The waits of the containers of the ``group``'s ``member``, in the order they began,
        each shown the memory free of the limits held and the limit it needs."""
        free = convert_megabytes(max((self._capacity or 0) - self._reserved, 0))
        return tuple(
            MemoryWait(waiter.asker, free, convert_megabytes(waiter.megabytes))
            for waiter in self._line
            if (waiter.group, waiter.member) == (group, member)
        )

    @asynccontextmanager
    async def hold(
        self, group: str, member: str, asker: str | None, megabytes: int | None
    ) -> AsyncIterator[None]:
        """Hold ``megabytes`` MB for a container of the ``group``'s ``member``, asked for by
        ``asker``, if anyone is named, for the block, waiting in line until they're free first,
        and give them back however the block ends, letting the next in line try; none waits
        or is held for no limit, or while the capacity isn't known. Cancelled while waiting,
        it leaves the line holding nothing."""
        capacity = None if megabytes is None else await self._read_capacity()
        if megabytes is None or capacity is None:
            yield
            return
        await self._take(_Waiter(group, member, asker, megabytes, asyncio.Event()), capacity)
        try:
            yield
        finally:
            self._give_back(megabytes)

    async def _read_capacity(self) -> int | None:
        """The MB the runner can give containers, found once; none without a runtime, or while
        it can't be found, the failure recorded on the span current."""
        async with self._finding:
            if self._capacity is None and self._find_capacity is not None:
                self._capacity = await _find(self._find_capacity)
            return self._capacity

    async def _take(self, waiter: _Waiter, capacity: int) -> None:
        """Hold ``waiter``'s limit, at once if it passes, else once it's let through, waiting in
        line meanwhile. Cancelled, it holds nothing."""
        needs = [each.megabytes for each in self._line]
        if count_passing(capacity, self._reserved, [*needs, waiter.megabytes]) > len(needs):
            self._reserved += waiter.megabytes
            return
        self._line.append(waiter)
        self.changed()
        try:
            await waiter.passed.wait()
        except asyncio.CancelledError:
            self._leave(waiter)
            raise

    def _leave(self, waiter: _Waiter) -> None:
        """Take ``waiter``, cancelled, out of the line, or give back its limit if it was let
        through already."""
        if waiter.passed.is_set():
            self._give_back(waiter.megabytes)
            return
        self._line.remove(waiter)
        self._admit()
        self.changed()

    def _give_back(self, megabytes: int) -> None:
        """Give back ``megabytes`` MB held, letting through those in line it makes room for."""
        self._reserved -= megabytes
        if self._line:
            self._admit()
            self.changed()

    def _admit(self) -> None:
        """Let through, holding their limits, those at the head of the line that may pass."""
        needs = [waiter.megabytes for waiter in self._line]
        passing = self._line[: count_passing(self._capacity or 0, self._reserved, needs)]
        for waiter in passing:
            self._reserved += waiter.megabytes
            waiter.passed.set()
        del self._line[: len(passing)]


async def _find(find_capacity: FindCapacity) -> int | None:
    """The capacity ``find_capacity`` finds; none when the runtime fails, recorded on the span
    current."""
    try:
        return await find_capacity()
    except RuntimeFailed as error:
        current_span().event(SpanEventName.HABITAT_CAPACITY_UNREAD, {"error": str(error)})
        return None


UNLIMITED = ContainerMemory()
"""A gate that counts no limits, so no container waits at it: where habitats are off."""
