"""The gate on free memory a coder or a check run passes before it starts, across the workspaces
a control plane serves: while less memory is free than the gate needs, it waits, reading the free
memory again every :data:`~orbit.agent.domain.memory.MEMORY_RECHECK`, with no timeout, keeping
the slot it took meanwhile."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from orbit.agent.application.ports import ReadAvailableMemory
from orbit.agent.domain.memory import MEMORY_RECHECK, MemoryWait, is_short_of_memory
from orbit.execution.cancelling import stop
from orbit.execution.sleeping import Sleep, sleep_for


def _unread() -> int | None:
    """Read no free memory: it can't be read."""
    return None


def _unwatched() -> None:
    """Note a change no one watches."""


@dataclass(frozen=True, eq=False)
class _Waiter:
    """A run of the ``group``'s ``member`` waiting for memory, asked for by ``asker``, if
    anyone is named, its wait ended early once ``dropped`` is set."""

    group: str
    member: str
    asker: str | None
    dropped: asyncio.Event

    def at(self, group: str, member: str | None, asker: str | None = None) -> bool:
        """Whether this is a run of the ``group``'s ``member``, or of any of its members if none
        is given, asked for by ``asker``, or by anyone if none is given."""
        return self.group == group and member in (None, self.member) and asker in (None, self.asker)


class MemoryGate:
    """A gate that lets a run start while the memory ``read`` says is free is at least what it
    needs, set by :meth:`set_needed`, none at first, so every run passes; and lets every run pass
    where the free memory can't be read. A run that finds too little free waits, reading again
    after each ``sleep`` of :data:`MEMORY_RECHECK`, until there's enough. ``changed`` is called
    whenever a run starts or stops waiting, or the free memory a waiting run last read
    changes."""

    def __init__(
        self,
        read: ReadAvailableMemory = _unread,
        sleep: Sleep = sleep_for,
        changed: Callable[[], None] = _unwatched,
    ) -> None:
        self._read = read
        self._sleep = sleep
        self.changed = changed
        self._needed: int | None = None
        self._free: dict[_Waiter, int] = {}  # Each run waiting -> the free memory it last read.

    def set_needed(self, needed: int | None) -> None:
        """Have runs need ``needed`` bytes free to start from now on, or none if it's none."""
        self._needed = needed

    def find_waits(self, group: str, member: str) -> tuple[MemoryWait, ...]:
        """The waits for memory of the runs of the ``group``'s ``member``, in the order they
        began."""
        needed = self._needed
        if needed is None:
            return ()
        return tuple(
            MemoryWait(waiter.asker, free, needed)
            for waiter, free in self._free.items()
            if waiter.at(group, member)
        )

    async def wait(self, group: str, member: str, asker: str | None = None) -> bool:
        """Wait until enough memory is free for a run of the ``group``'s ``member``, asked for
        by ``asker``, if anyone is named, to start; returns whether it may, false if its wait
        was dropped. Cancelled, it stops waiting."""
        free = self._read()
        if not is_short_of_memory(free, self._needed):
            return True
        assert free is not None  # A run waits only on a free memory read.
        waiter = _Waiter(group, member, asker, asyncio.Event())
        self._free[waiter] = free
        self.changed()
        try:
            return await self._wait_out(waiter)
        finally:
            del self._free[waiter]
            self.changed()

    def drop(self, group: str, member: str | None = None, asker: str | None = None) -> None:
        """End the waits of the runs of the ``group``'s ``member``, or of its every one if none
        is given, asked for by ``asker``, or by anyone if none is given, so they don't start."""
        for waiter in self._free:
            if waiter.at(group, member, asker):
                waiter.dropped.set()

    async def _wait_out(self, waiter: _Waiter) -> bool:
        """Read the free memory after each sleep until enough is free for ``waiter``, true, or
        its wait is dropped, false, noting each new reading."""
        while await self._sleep_unless_dropped(waiter.dropped):
            free = self._read()
            if not is_short_of_memory(free, self._needed):
                return True
            assert free is not None  # Too little is free only when it's read.
            if free != self._free[waiter]:
                self._free[waiter] = free
                self.changed()
        return False

    async def _sleep_unless_dropped(self, dropped: asyncio.Event) -> bool:
        """Sleep for :data:`MEMORY_RECHECK`; returns whether it slept it out, false once
        ``dropped`` is set first."""
        sleeping = asyncio.create_task(self._sleep_out())
        watching = asyncio.create_task(dropped.wait())
        try:
            await asyncio.wait({sleeping, watching}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            await stop(sleeping)
            await stop(watching)
        return not dropped.is_set()

    async def _sleep_out(self) -> None:
        """Sleep for :data:`MEMORY_RECHECK`."""
        await self._sleep(MEMORY_RECHECK)


@dataclass(frozen=True)
class MemorySeat:
    """A workspace's place at the memory gate ``gate`` gives, for the workspace ``group``'s
    session ``member`` says, which may say another from one call to the next."""

    gate: Callable[[], MemoryGate]
    group: str
    member: Callable[[], str]

    async def wait(self, asker: str | None = None) -> bool:
        """Wait for enough free memory, as :meth:`MemoryGate.wait` does, for a run asked for by
        ``asker``, if anyone is named."""
        return await self.gate().wait(self.group, self.member(), asker)

    def drop(self, asker: str | None = None) -> None:
        """End the waits for memory of the session's runs asked for by ``asker``, or of its
        every run if none is given."""
        self.gate().drop(self.group, self.member(), asker)

    @property
    def waits(self) -> tuple[MemoryWait, ...]:
        """The session's runs' waits for memory, in the order they began."""
        return self.gate().find_waits(self.group, self.member())


UNGATED = MemoryGate()
"""A gate that needs no memory, so no run waits at it: where runs start outside a control
plane."""
