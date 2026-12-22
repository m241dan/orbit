"""Handing the repository over: what a read-only orbit does as the user answers the offer to
own it."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from orbit.agent.application.outbox import EventSink
from orbit.agent.domain.ownership import OWNED_NOTE
from orbit.protocol import (
    INTERNAL,
    ErrorOccurred,
    Notice,
    OwnershipDeclined,
    OwnershipTaken,
    TakeOwnership,
)


class Offer(Protocol):
    """The offer of the repository, as a ``Takeover`` holds it."""

    def answer(self, take: bool) -> None: ...


class Queue(Protocol):
    """The work queued while read-only, as ``WorkCommands`` holds it."""

    def taking(self) -> None: ...

    def taken(self) -> None: ...

    async def own(self, command_id: str) -> None: ...


@dataclass(frozen=True)
class HandoverParts:
    """What a handover acts on: the ``offer`` it answers, the ``queue`` of work it runs once
    owning, the ``events`` it publishes into, ``owned``, called as the repository is taken,
    ``publish_catalog``, which sends every listening connection the catalog, ``recover``, which
    imports the fallback files the owner left and returns notes on them, ``recount``, which
    reads the repository's super review count and the holds on merges kept again, ``detect``,
    which starts detecting the habitat and waits for its first detection to end,
    ``check_modes``, which refuses the ``TakeOwnership`` once closing or while the session is
    halted, as a work command sent directly is refused after its own wait, ``kick``,
    which starts the reviews waiting, ``start_schedules``, which starts firing the
    ``schedule`` triggers, as the owner's opening would, and ``start_owned``, which starts the
    background work only the owner does: dropping the copies left and detecting the habitat."""

    offer: Offer
    queue: Queue
    events: EventSink
    owned: Callable[[], None]
    publish_catalog: Callable[[], Awaitable[None]]
    recover: Callable[[], Awaitable[Sequence[str]]]
    recount: Callable[[], Awaitable[None]]
    detect: Callable[[], Awaitable[None]]
    check_modes: Callable[[TakeOwnership], None]
    kick: Callable[[], None]
    start_schedules: Callable[[], None]
    start_owned: Callable[[], None]


class Handover:
    """Answers ``TakeOwnership`` with the parts in ``parts``.

    Declining it publishes ``OwnershipDeclined``. Taking it calls ``owned``, then publishes
    ``OwnershipTaken``, a notice and a ``Catalog`` with this workspace no longer read-only. It
    then runs ``recover``, which imports the fallback files the owner left into the log, as the
    owner's startup does, and publishes a notice for each of the notes it returns; one that
    fails, however it does, is reported as an ``ErrorOccurred`` coded ``internal``, its files
    left for the next owner's start, and the takeover goes on. It then reads the super review
    count and the holds on merges the owner left again, so the work queued acts on them;
    announcing failing otherwise is reported the same way, the rest
    of the announcement skipped. It then detects the habitat, waiting for its first detection
    to end, so the work queued is judged by the habitat stored, and runs that work, in order,
    even if announcing the ownership failed; but if orbit began closing or the session was
    halted meanwhile, ``check_modes``' refusal propagates instead, as it does for a work command
    sent directly, and the work stays queued, for the next command once owning to run. It
    kicks the reviews waiting and starts the schedules and the owner's background work even if
    detecting the habitat or running the queued work fails or is refused; once closing, those
    start nothing, as the host's ``kick`` and ``start_schedules`` check for closing and what
    ``start_owned`` starts was closed already.
    """

    def __init__(self, parts: HandoverParts) -> None:
        self._parts = parts

    async def answer(self, command: TakeOwnership, command_id: str) -> None:
        """Answer the offer of the repository: own it, if ``command`` takes it, and run the work
        queued for ``command_id``; refused when no offer is open, and, once owning, if closing or
        halted by the time the habitat is detected."""
        self._parts.offer.answer(command.take)
        if not command.take:
            await self._parts.events.put(OwnershipDeclined())
            return
        # Work sent from here on joins the queue, so it runs after the work queued before.
        self._parts.queue.taking()
        try:
            await self._announce_reporting()
        finally:
            # Owned even if announcing it failed, and no offer comes again to run the queue.
            try:
                await self._run_queued(command, command_id)
            finally:
                self._parts.queue.taken()

    async def _run_queued(self, command: TakeOwnership, command_id: str) -> None:
        """Detect the habitat and run the work queued for ``command_id``, unless ``command`` is
        refused by then, then kick the reviews waiting and start the schedules and the owner's
        background work, even if detecting the habitat or running the queued work fails."""
        try:
            await self._parts.detect()
            # Closing or a halt may have begun during the wait.
            self._parts.check_modes(command)
            await self._parts.queue.own(command_id)
        finally:  # After the queued work, so its tasks get agents first, even if it fails.
            self._parts.kick()
            self._parts.start_schedules()
            self._parts.start_owned()

    async def _announce_reporting(self) -> None:
        """Announce the ownership, reporting a failure as an ``ErrorOccurred`` coded
        ``internal``, as nothing waits on its answer and the queued work runs regardless."""
        try:
            await self._announce()
        except Exception as exc:
            await self._report(exc)

    async def _report(self, exc: Exception) -> None:
        """Publish ``exc`` as an ``ErrorOccurred`` coded ``internal``."""
        await self._parts.events.put(ErrorOccurred(code=INTERNAL, message=str(exc)))

    async def _announce(self) -> None:
        """Say this orbit owns the repository now, send the catalog saying so, recover the
        fallback files the owner left and read the super review count and the holds on merges
        it left."""
        self._parts.owned()
        await self._parts.events.put(OwnershipTaken())
        await self._parts.events.put(Notice(message=OWNED_NOTE))
        await self._parts.publish_catalog()  # Other workspaces' connections learn it here.
        await self._recover_parked()
        await self._parts.recount()

    async def _recover_parked(self) -> None:
        """Recover the fallback files the owner left, publishing a notice for each recovered or
        an error if that failed, however it did."""
        try:
            notes = await self._parts.recover()
        except Exception as exc:
            await self._report(exc)
            return
        for note in notes:
            await self._parts.events.put(Notice(message=note))
