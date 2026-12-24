from collections.abc import Awaitable, Callable, Iterator, Mapping
from functools import partial

from orbit.agent.application.closing import close_all
from orbit.agent.application.consultations import Consultations
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.outbox import EventSink
from orbit.agent.application.planner_seat import (
    PlannerSeat,
    SeatHooks,
    SeatLanes,
    SeatParts,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.depth_notes import NO_PLANNER_NOTES, DepthNotes, PlannerNotes
from orbit.agent.domain.refusals import Refused, unknown
from orbit.agent.domain.role_lanes import conversational_roles
from orbit.agent.domain.roles import Role, disabled_note
from orbit.agent.domain.sessions import SavedConsultation, SavedConversation
from orbit.protocol import (
    NOT_CONFIGURED,
    PLANNER,
    ApprovalRequested,
    BusyLane,
    DecideApproval,
)


class ConversationSeats:
    """The seats in a lane take turns, one answering there at a time; while the ``hooks`` say the
    session is halted, no turn waiting starts until :meth:`start_waiting`."""

    def __init__(self, desk: AgentDesk, tasks: Tasks, events: EventSink, hooks: SeatHooks) -> None:
        self._desk = desk
        names = dict.fromkeys((PLANNER, *conversational_roles(desk.agents.roles)))
        consultations = Consultations(self.get, self._roles, events.put_nowait, hooks)
        self._consultations = consultations
        lanes = SeatLanes(events.put_nowait, self._advance)
        parts = SeatParts(desk, tasks, events, hooks, lanes, consultations.ask)
        self._seats = {name: PlannerSeat(parts, name) for name in names}
        self._seatless_conversations: dict[str, SavedConversation] = {}

    def _roles(self) -> Mapping[str, Role]:
        return self._desk.agents.roles

    def _advance(self, lane: BusyLane) -> None:
        for seat in self._in(lane):
            seat.advance()

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._seats)

    @property
    def planner(self) -> PlannerSeat:
        return self._seats[PLANNER]

    def get(self, role: str) -> PlannerSeat | None:
        return self._seats.get(role)

    def seat(self, role: str, problem: str, listing: str) -> PlannerSeat:
        """Raises :class:`Refused`, coded ``not_configured`` for a disabled conversational role
        and ``unknown`` for another role without a seat."""
        seat = self._seats.get(role)
        if seat is not None:
            return seat
        found = self._desk.agents.roles.get(role)
        if found is not None and found.conversation:
            raise Refused(NOT_CONFIGURED, disabled_note(role))
        raise unknown(problem, listing, self.names)

    @property
    def answering(self) -> tuple[str, ...]:
        return tuple(name for name, seat in self._seats.items() if seat.running)

    @property
    def lanes(self) -> tuple[BusyLane, ...]:
        return tuple(dict.fromkeys(seat.lane for seat in self._open()))

    def busy(self) -> dict[BusyLane, bool]:
        return {lane: any(seat.running for seat in self._in(lane)) for lane in self.lanes}

    def cancel(self, lane: BusyLane) -> tuple[str, ...]:
        for seat in self._in(lane):
            seat.cancel()
        return tuple(role for role, seat in self._seats.items() if seat.lane == lane)

    def _open(self) -> Iterator[PlannerSeat]:
        return (seat for seat in self._seats.values() if not seat.disabled)

    def _in(self, lane: BusyLane) -> Iterator[PlannerSeat]:
        return (seat for seat in self._seats.values() if seat.lane == lane)

    @property
    def conversations(self) -> dict[str, SavedConversation]:
        held = {name: seat.conversation for name, seat in self._seats.items()}
        return {name: c for name, c in held.items() if c is not None} | self._seatless_conversations

    @property
    def consultations(self) -> tuple[SavedConsultation, ...]:
        return self._consultations.saved

    @property
    def last_consultation(self) -> int:
        return self._consultations.last

    def asker(self, role: str) -> str | None:
        return self._consultations.asker(role)

    def is_awaiting_reply(self, role: str) -> bool:
        """Whether ``role`` has a consultation unanswered, or a message delivered still to hear."""
        return self._seats[role].has_unheard or any(
            asked.asker == role for asked in self._consultations.saved
        )

    @property
    def approvals(self) -> tuple[ApprovalRequested, ...]:
        return self._consultations.approvals.waiting

    def note_viewers(self, count: int) -> None:
        self._consultations.approvals.note_viewers(count)

    async def decide(self, command: DecideApproval) -> None:
        """Raises :class:`Refused` when the consultation ``command`` decides on isn't held."""
        await self._consultations.decide(command)

    def leave(self) -> None:
        self._consultations.leave()

    def stay(self) -> None:
        self._consultations.stay()

    async def settle(self) -> None:
        await self._consultations.settle()

    @property
    def notes(self) -> tuple[str, ...]:
        return self.planner.notes

    @property
    def depth_notes(self) -> DepthNotes:
        return self.planner.depth_notes

    def tell(self, note: str) -> None:
        self.planner.tell(note)

    def replace(
        self,
        conversations: Mapping[str, SavedConversation],
        notes: PlannerNotes = NO_PLANNER_NOTES,
        consultations: tuple[SavedConsultation, ...] = (),
        last_consultation: int = 0,
    ) -> None:
        """Have each role carry on its conversation among ``conversations``; the old ones are
        closed by :meth:`close_retired` once the switch is done, and ``consultations`` answered by
        :meth:`settle`."""
        self._consultations.replace(consultations, last_consultation)
        for name, seat in self._seats.items():
            seat.drop_waiting()
            seat.replace(conversations.get(name), notes if name == PLANNER else NO_PLANNER_NOTES)
        self._seatless_conversations = {
            name: c for name, c in conversations.items() if name not in self._seats
        }

    async def close_retired(self) -> None:
        """Close each role's retired conversations, every role's even if one fails."""
        await close_all(self._each(PlannerSeat.close_retired))

    async def stop_turns(self, *, final: bool) -> None:
        """Cancel each role's turn and wait for them to end; the consultations held stop expiring
        until :meth:`restart_expiry`, and unless ``final`` the others are answered as cancelled."""
        self._consultations.hold()
        self._consultations.stop_expiry()
        for seat in self._seats.values():
            seat.hold()
        try:
            await close_all(self._each(PlannerSeat.stop_turn))
        finally:
            for seat in self._seats.values():
                seat.drop_waiting()
            self._consultations.release()
        if not final:
            await self._consultations.cancel()

    def restart_expiry(self) -> None:
        self._consultations.restart_expiry()

    def start_waiting(self) -> None:
        for seat in self._seats.values():
            seat.advance()

    async def close(self) -> None:
        await close_all(self._each(PlannerSeat.close))

    def _each(
        self, stop: Callable[[PlannerSeat], Awaitable[None]]
    ) -> list[Callable[[], Awaitable[None]]]:
        return [partial(stop, seat) for seat in self._seats.values()]
