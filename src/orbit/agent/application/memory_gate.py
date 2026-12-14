"""The gate on free memory a coder or a check run passes before it starts, across the workspaces
a control plane serves: while less memory is free than the gate needs, it waits, with no timeout,
keeping the slot it took meanwhile, while one loop reads the free memory again every
:data:`~orbit.agent.domain.memory.MEMORY_RECHECK` for all the runs waiting."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from orbit.agent.application.container_memory import UNLIMITED, ContainerMemory
from orbit.agent.application.ports import ReadAvailableMemory
from orbit.agent.domain.memory import (
    MEMORY_RECHECK,
    MemoryWait,
    convert_to_shown_memory,
    is_short_of_memory,
)
from orbit.execution.cancelling import stop
from orbit.execution.racing import run_unless
from orbit.execution.sleeping import Sleep, sleep_for


def _unread() -> int | None:
    """Read no free memory: it can't be read."""
    return None


def _unwatched() -> None:
    """Note a change no one watches."""


def _find_unlimited() -> ContainerMemory:
    """The gate on containers' limits no container waits at."""
    return UNLIMITED


async def _await_end(polling: asyncio.Task[None]) -> None:
    """Wait for ``polling`` to end, raising its error, without cancelling it when cancelled."""
    await asyncio.shield(polling)


@dataclass(frozen=True, eq=False)
class _Waiter:
    """A run of the ``group``'s ``member`` waiting for memory, asked for by ``asker``, if
    anyone is named, its wait ended early once ``dropped`` is set, and let through once
    ``passed`` is."""

    group: str
    member: str
    asker: str | None
    dropped: asyncio.Event
    passed: asyncio.Event

    def at(self, group: str, member: str | None, asker: str | None = None) -> bool:
        """Whether this is a run of the ``group``'s ``member``, or of any of its members if none
        is given, asked for by ``asker``, or by anyone if none is given."""
        return self.group == group and member in (None, self.member) and asker in (None, self.asker)


class MemoryGate:
    """A gate that lets a run start while the memory ``read`` says is free is at least what it
    needs, set by :meth:`set_needed`, none at first, so every run passes; and lets every run pass
    where the free memory can't be read. While runs find too little free, one loop reads again
    after each ``sleep`` of :data:`MEMORY_RECHECK`, letting them all through once there's enough.
    ``changed`` is called whenever a run starts or stops waiting, or the free memory the runs
    waiting are shown, to a tenth of a GB, changes: at most once per reading."""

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
        # Each run waiting -> the free memory it's shown, to a tenth of a GB.
        self._free: dict[_Waiter, int] = {}
        self._polling: asyncio.Task[None] | None = None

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
        waiter = _Waiter(group, member, asker, asyncio.Event(), asyncio.Event())
        self._free[waiter] = convert_to_shown_memory(free)
        self.changed()
        try:
            await run_unless(waiter.passed.wait(), self._end_early(waiter, self._poll()))
            return waiter.passed.is_set()
        finally:
            await self._leave(waiter)

    def drop(self, group: str, member: str | None = None, asker: str | None = None) -> None:
        """End the waits of the runs of the ``group``'s ``member``, or of its every one if none
        is given, asked for by ``asker``, or by anyone if none is given, so they don't start."""
        for waiter in self._free:
            if waiter.at(group, member, asker):
                waiter.dropped.set()

    async def _end_early(self, waiter: _Waiter, polling: asyncio.Task[None]) -> None:
        """Wait until ``waiter``'s wait is dropped or ``polling`` ends, raising its error."""
        await run_unless(waiter.dropped.wait(), _await_end(polling))

    def _poll(self) -> asyncio.Task[None]:
        """The loop reading the free memory for the runs waiting, started unless it runs."""
        if self._polling is None or self._polling.done():
            self._polling = asyncio.create_task(self._poll_while_waited())
        return self._polling

    async def _leave(self, waiter: _Waiter) -> None:
        """Take ``waiter`` out of the runs waiting, unless it was let through, stopping the loop
        once none is left."""
        if waiter not in self._free:
            return
        del self._free[waiter]
        self.changed()
        polling = self._polling
        if self._free or polling is None or polling.done():
            return
        self._polling = None
        await stop(polling)

    async def _poll_while_waited(self) -> None:
        """Read the free memory after each sleep for as long as runs wait."""
        while self._free:
            await self._sleep(MEMORY_RECHECK)
            self._recheck(self._read())

    def _recheck(self, free: int | None) -> None:
        """Let every run waiting but dropped through if ``free`` bytes are enough, or else show
        them all ``free``, noting a change once."""
        if is_short_of_memory(free, self._needed):
            assert free is not None  # Too little is free only when it's read.
            self._show(convert_to_shown_memory(free))
            return
        passing = [waiter for waiter in self._free if not waiter.dropped.is_set()]
        for waiter in passing:
            del self._free[waiter]
            waiter.passed.set()
        if passing:
            self.changed()

    def _show(self, shown: int) -> None:
        """Show every run waiting ``shown`` bytes free, noting it if any was shown otherwise."""
        if all(free == shown for free in self._free.values()):
            return
        self._free = dict.fromkeys(self._free, shown)
        self.changed()


@dataclass(frozen=True)
class MemorySeat:
    """A workspace's place at the memory gate ``gate`` gives, and at the gate on the
    ``containers``' limits, none by default, for the workspace ``group``'s session ``member``
    says, which may say another from one call to the next."""

    gate: Callable[[], MemoryGate]
    group: str
    member: Callable[[], str]
    containers: Callable[[], ContainerMemory] = _find_unlimited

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
        """The session's runs' waits for free memory, in the order they began, then its
        containers' waits for memory free of the limits held, in theirs."""
        member = self.member()
        gated = self.gate().find_waits(self.group, member)
        return (*gated, *self.containers().find_waits(self.group, member))


UNGATED = MemoryGate()
"""A gate that needs no memory, so no run waits at it: where runs start outside a control
plane."""
