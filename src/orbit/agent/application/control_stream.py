from collections.abc import Callable, Iterable, Sequence
from typing import Protocol

from orbit.agent.application.connection import Connections, SessionConnection
from orbit.agent.application.keeper import Clock
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import ReadFailed, UsageLedger
from orbit.agent.domain.streams import check_streams
from orbit.agent.domain.usage_totals import (
    DayTotals,
    UsageRow,
    add_usage_row,
    day_start,
    roll_today_over,
    totals_event,
    usage_totals,
)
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
    and the usage totals, at once as each starts watching and whenever they change; a failure
    reading the totals in the background is published in ``events``. The totals are read from
    ``ledger`` when the first watcher arrives and again after :meth:`reread_totals`, and kept
    running in between, each row recorded added to them and today rolled over at its start."""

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
        self._running_totals: DayTotals | None = None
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
        totals = await self._find_totals()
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

    def add_usage(self, row: UsageRow) -> None:
        if self._running_totals is None:
            self.reread_totals()
            return
        self._change_count += 1
        self._running_totals = add_usage_row(self._roll_today_over(self._running_totals), row)
        self._broadcast(totals_event(self._running_totals.totals))

    def reread_totals(self) -> None:
        self._running_totals = None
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
            self._broadcast(await self._read_and_keep())

    def _roll_today_over(self, totals: DayTotals) -> DayTotals:
        return roll_today_over(totals, day_start(self._clock()))

    async def _find_totals(self) -> UsageTotals | ErrorOccurred:
        if self._running_totals is None:
            return await self._read_and_keep()
        self._running_totals = self._roll_today_over(self._running_totals)
        return totals_event(self._running_totals.totals)

    async def _read_and_keep(self) -> UsageTotals | ErrorOccurred:
        changes = self._change_count
        fresh = await self._read_ledger()
        if isinstance(fresh, ErrorOccurred):
            return fresh
        if self._change_count == changes:
            self._running_totals = fresh
        return totals_event((self._running_totals or fresh).totals)

    async def _read_ledger(self) -> DayTotals | ErrorOccurred:
        day = day_start(self._clock())
        if self._ledger is None:
            return DayTotals(day, usage_totals({}, {}))
        try:
            totals = await self._ledger.read_usage_totals(day)
        except ReadFailed as exc:
            return ErrorOccurred(code=INTERNAL, message=str(exc))
        return DayTotals(day, totals)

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
