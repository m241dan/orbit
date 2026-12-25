from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from orbit.agent.application.outbox import EventSink
from orbit.agent.application.takeover import Decision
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
    def answer(self, decision: Decision) -> None: ...


class Queue(Protocol):
    def taking(self) -> None: ...

    def taken(self) -> None: ...

    async def own(self, command_id: str) -> None: ...


@dataclass(frozen=True)
class HandoverParts:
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
    """Answers ``TakeOwnership``: a failure announcing the ownership is published, and the work
    queued runs even then, unless closing or halting refuses it; the reviews, schedules and
    owner's background work start however that ends."""

    def __init__(self, parts: HandoverParts) -> None:
        self._parts = parts

    async def answer(self, command: TakeOwnership, command_id: str) -> None:
        """Raises :class:`Refused` when no offer is open, and, once owning, when closing or halted
        by the time the habitat is detected."""
        decision = Decision.TAKE if command.take else Decision.DECLINE
        self._parts.offer.answer(decision)
        if decision is Decision.DECLINE:
            await self._parts.events.put(OwnershipDeclined())
            return
        self._parts.queue.taking()
        try:
            await self._announce_reporting()
        finally:
            try:
                await self._run_queued(command, command_id)
            finally:
                self._parts.queue.taken()

    async def _run_queued(self, command: TakeOwnership, command_id: str) -> None:
        try:
            await self._parts.detect()
            self._parts.check_modes(command)
            await self._parts.queue.own(command_id)
        finally:
            self._parts.kick()
            self._parts.start_schedules()
            self._parts.start_owned()

    async def _announce_reporting(self) -> None:
        try:
            await self._announce()
        except Exception as exc:
            await self._report(exc)

    async def _report(self, exc: Exception) -> None:
        await self._parts.events.put(ErrorOccurred(code=INTERNAL, message=str(exc)))

    async def _announce(self) -> None:
        self._parts.owned()
        await self._parts.events.put(OwnershipTaken())
        await self._parts.events.put(Notice(message=OWNED_NOTE))
        await self._parts.publish_catalog()
        await self._recover_parked()
        await self._parts.recount()

    async def _recover_parked(self) -> None:
        try:
            notes = await self._parts.recover()
        except Exception as exc:
            await self._report(exc)
            return
        for note in notes:
            await self._parts.events.put(Notice(message=note))
