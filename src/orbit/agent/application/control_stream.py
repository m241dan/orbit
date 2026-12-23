from collections.abc import Callable, Iterable, Sequence
from typing import Protocol

from orbit.agent.application.connection import Connections, SessionConnection
from orbit.agent.application.keeper import Clock
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import ReadFailed, UsageLedger
from orbit.agent.domain.streams import check_streams
from orbit.agent.domain.usage_totals import day_start, totals_event, usage_totals
from orbit.protocol import (
    CONTROL_PLANE_STREAM,
    INTERNAL,
    AgentExited,
    AgentRef,
    AgentsChanged,
    AgentStarted,
    ErrorOccurred,
    Event,
    EventEnvelope,
    UsageTotals,
)


class ControlEvents(Protocol):
    def stamp(self, item: Event) -> EventEnvelope: ...

    async def put(self, item: Event) -> None: ...


class ControlStream:
    """Tells the connections watching it, among those ``everywhere`` gives, every agent running
    and today's usage totals from ``ledger``, at once as each starts watching and whenever they
    change; a failure reading the totals in the background is published in ``events``."""

    def __init__(
        self,
        events: ControlEvents,
        everywhere: Callable[[], Iterable[Connections]],
        ledger: UsageLedger | None,
        clock: Clock,
    ) -> None:
        self._stamp = events.stamp
        self._everywhere = everywhere
        self._ledger = ledger
        self._clock = clock
        self._agents: dict[tuple[str, str], AgentRef] = {}
        self._change_count = 0
        self._stale = False
        self._reader = Background("usage totals", events.put)

    async def watch(self, connection: SessionConnection, streams: Sequence[str]) -> None:
        """Raises :class:`Refused`, coded ``unknown``, changing nothing, unless each of ``streams``
        is one there is."""
        check_streams(streams)
        if CONTROL_PLANE_STREAM not in streams or CONTROL_PLANE_STREAM in connection.streams:
            connection.streams = frozenset(streams)
            return
        changes = self._change_count
        totals = await self._totals()
        connection.streams = frozenset(streams)
        connection.tell(self._stamp(self._agents_changed()))
        connection.tell(self._stamp(totals))
        if self._change_count != changes:
            self._refresh()

    @property
    def agents(self) -> tuple[AgentRef, ...]:
        """The agents running, oldest first, copied at once so that any thread may read them."""
        return tuple(self._agents.values())

    def observe(self, workspace_id: str, envelope: EventEnvelope) -> None:
        event = envelope.payload
        if isinstance(event, AgentStarted):
            assert envelope.session is not None, "An agent's events are its session's."
            self._agents[workspace_id, event.agent_id] = AgentRef(
                workspace=workspace_id,
                session=envelope.session,
                agent_id=event.agent_id,
                role=event.role,
                task_id=event.task_id,
            )
        elif (
            not isinstance(event, AgentExited)
            or self._agents.pop((workspace_id, event.agent_id), None) is None
        ):
            return
        self._broadcast(self._agents_changed())

    def totals_changed(self) -> None:
        self._change_count += 1
        if self._watchers():
            self._refresh()

    async def close(self) -> None:
        await self._reader.close()

    def _refresh(self) -> None:
        self._stale = True
        self._reader.start(self._send_totals())

    async def _send_totals(self) -> None:
        while self._stale:
            self._stale = False
            self._broadcast(await self._totals())

    async def _totals(self) -> UsageTotals | ErrorOccurred:
        if self._ledger is None:
            return totals_event(usage_totals({}, {}, {}))
        try:
            totals = await self._ledger.totals(day_start(self._clock()))
        except ReadFailed as exc:
            return ErrorOccurred(code=INTERNAL, message=str(exc))
        return totals_event(totals)

    def _agents_changed(self) -> AgentsChanged:
        return AgentsChanged(agents=tuple(self._agents.values()))

    def _watchers(self) -> list[SessionConnection]:
        return [
            connection
            for connections in self._everywhere()
            for connection in connections.watching(CONTROL_PLANE_STREAM)
        ]

    def _broadcast(self, event: Event) -> None:
        watchers = self._watchers()
        if not watchers:
            return
        envelope = self._stamp(event)
        for connection in watchers:
            connection.tell(envelope)
