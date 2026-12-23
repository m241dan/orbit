from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field

from orbit.agent.application.approvals import Approvals, Held
from orbit.agent.application.planner_seat import PlannerSeat, SeatHooks, WaitingTurn
from orbit.agent.application.ports import Reply
from orbit.agent.domain.consult_limits import ConsultCount
from orbit.agent.domain.consultations import (
    CANCELLED,
    DECLINED,
    EXPIRED,
    RESTARTED,
    SWITCHED,
    interrupted_message,
)
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import Role
from orbit.agent.domain.sessions import SavedConsultation
from orbit.protocol import (
    UNKNOWN,
    ApprovalDecided,
    ApprovalDecision,
    ApprovalRequested,
    ConsultationAnswered,
    ConsultationAsked,
    DecideApproval,
    Event,
    TurnEndReason,
    extract_title,
)
from orbit.tracing import AttributeKey, Span, current_span


def label(role: str) -> str:
    return role[:1].upper() + role[1:]


def asked_note(consultant: str, number: int) -> str:
    return f"Asked the {consultant} (consultation {number}); its reply will arrive as a message."


def word_consultant_held(consultant: str, number: int) -> str:
    return (
        f"Asked the {consultant} (consultation {number}), past your hourly limit, so it waits for"
        " the user's approval; its reply, or why it was interrupted, will arrive as a message."
    )


def reply_message(consultant: str, title: str, number: int, reply: str) -> str:
    return f"{label(consultant)}'s reply to '{title}' (consultation {number}):\n{reply}"


def consultation_of(request: ApprovalRequested) -> int:
    return request.consultation


def refusal(asker: str, role: Role, consultant: str) -> str | None:
    if consultant in role.consults:
        return None
    named = ", ".join(role.consults)
    return f"The {asker} can't consult {consultant!r}; it consults {named}."


@dataclass
class Consultation:
    number: int
    asker: str
    consultant: str
    message: str
    cause: Span
    asked: float
    position: int = field(default=0)
    interruption: str = field(default=RESTARTED)
    span: Span | None = field(default=None)

    @property
    def title(self) -> str:
        return extract_title(self.message)

    @property
    def saved(self) -> SavedConsultation:
        return SavedConsultation(
            number=self.number,
            asker=self.asker,
            consultant=self.consultant,
            title=self.title,
            why=self.interruption,
        )


class Consultations:
    def __init__(
        self,
        seats: Callable[[str], PlannerSeat | None],
        roles: Callable[[], Mapping[str, Role]],
        post: Callable[[Event], None],
        hooks: SeatHooks,
    ) -> None:
        self._seats = seats
        self._roles = roles
        self._post = post
        self._tracing = hooks.tracing
        self._save = hooks.save
        self._count = 0
        self._pending: dict[int, Consultation] = {}
        self._owed: list[SavedConsultation] = []
        self._asker_by_consultant: dict[str, str] = {}
        self._held = False
        self._leaving = False
        self._clock = hooks.timer.clock
        self._counts_by_role: dict[str, ConsultCount] = {}
        self.approvals = Approvals[ApprovalRequested, PlannerSeat](
            post, self._expired, hooks.timer, consultation_of
        )

    @property
    def saved(self) -> tuple[SavedConsultation, ...]:
        return (*self._owed, *(asked.saved for asked in self._pending.values()))

    @property
    def last(self) -> int:
        return self._count

    def asker(self, consultant: str) -> str | None:
        return self._asker_by_consultant.get(consultant)

    def hold(self) -> None:
        """Leave the consultations whose turns end pending, as turns stop, until :meth:`release`."""
        self._held = True

    def release(self) -> None:
        self._held = False

    async def cancel(self) -> None:
        held = {request.consultation for request in self.approvals.waiting}
        cancelled = [asked for asked in self._pending.values() if asked.number not in held]
        for asked in cancelled:
            self._drop(asked, CANCELLED)
        await self._save()

    def stop_expiry(self) -> None:
        self.approvals.pause()

    def restart_expiry(self) -> None:
        self.approvals.unpause()

    def leave(self) -> None:
        """Have the consultations pending saved as interrupted by a switch of session, refusing
        decisions on those held until the session stays or is replaced."""
        self._leaving = True
        for asked in self._pending.values():
            asked.interruption = SWITCHED
        for request in self.approvals.waiting:
            self._post(_decided(request.consultation, "deny"))

    def stay(self) -> None:
        self._leaving = False
        for asked in self._pending.values():
            asked.interruption = RESTARTED
        for request in self.approvals.waiting:
            self._post(request)

    def replace(self, saved: tuple[SavedConsultation, ...], last: int = 0) -> None:
        """Forget the consultations pending and hold ``saved``, those of the session opened, to
        answer by :meth:`settle`, numbering the next after ``last``."""
        self._pending, self._owed = {}, list(saved)
        self._count = last
        self._leaving = False
        self.approvals.clear()

    async def settle(self) -> None:
        owed, self._owed = self._owed, []
        for saved in owed:
            self._interrupted(saved, saved.why, None)
        await self._save()

    async def ask(self, asker: str, consultant: str, message: str, cause: Span) -> Reply:
        seat = self._consultant(asker, consultant, message)
        if isinstance(seat, str):
            return Reply(seat, is_error=True)
        self._count += 1
        now = self._clock()
        asked = Consultation(self._count, asker, consultant, message, cause, now)
        self._pending[asked.number] = asked
        count = self._counts_by_role.get(asker, ConsultCount())
        if count.needs_approval(self._roles()[asker].consult_limit_per_hour, now):
            self.approvals.hold(_request(asked, count.recent(now)), seat)
            await self._save()
            return Reply(word_consultant_held(consultant, asked.number))
        self._start(asked, seat)
        await self._save()
        return Reply(asked_note(consultant, asked.number))

    def _start(self, asked: Consultation, seat: PlannerSeat) -> None:
        count = self._counts_by_role.get(asked.asker, ConsultCount())
        self._counts_by_role[asked.asker] = count.counted(self._clock())
        seat.wait(self._turn(asked, seat))

    async def decide(self, command: DecideApproval) -> None:
        """Settle the consultation held that ``command`` decides on. Raises :class:`Refused`,
        coded ``unknown``, for one that isn't held."""
        held = None if self._leaving else self.approvals.take(command.consultation)
        if held is None:
            message = f"No consultation {command.consultation} is waiting for approval."
            raise Refused(UNKNOWN, message)
        asked = self._pending[command.consultation]
        if command.decision == "allow_hour":
            count = self._counts_by_role.get(asked.asker, ConsultCount())
            self._counts_by_role[asked.asker] = count.freed(self._clock())
        self._post(_decided(asked.number, command.decision))
        if command.decision == "deny":
            self._drop(asked, DECLINED)
        else:
            self._start(asked, held.work)
        if command.decision == "allow_hour":
            self._free(asked.asker)
        await self._save()

    def _free(self, asker: str) -> None:
        for held in self.approvals.take_where(lambda request: request.asker == asker):
            self._post(_decided(held.request.consultation, "allow_hour"))
            self._start(self._pending[held.request.consultation], held.work)

    async def _expired(self, held: Held[ApprovalRequested, PlannerSeat]) -> None:
        self._post(_decided(held.request.consultation, "deny"))
        self._drop(self._pending[held.request.consultation], EXPIRED)
        await self._save()

    def _drop(self, asked: Consultation, why: str) -> None:
        del self._pending[asked.number]
        self._interrupted(asked.saved, why, asked.span or asked.cause)

    def _consultant(self, asker: str, consultant: str, message: str) -> PlannerSeat | str:
        problem = refusal(asker, self._roles()[asker], consultant)
        if problem is not None:
            return problem
        if not message.strip():
            return "A consultation needs a message."
        seat = self._seats(consultant)
        if seat is None or seat.disabled:
            return f"The {consultant} can't be consulted now."
        return seat.moved or seat

    def _turn(self, asked: Consultation, seat: PlannerSeat) -> WaitingTurn:
        async def answered(reason: TurnEndReason, reply: str, why: str | None) -> None:
            await self._answer(asked, reason, reply, why)

        return WaitingTurn(
            asked.message,
            seat.settings,
            lambda: self._opened(asked),
            answered,
            lambda position: self._place(asked, position),
        )

    @contextmanager
    def _opened(self, asked: Consultation) -> Iterator[Span]:
        waited = self._clock() - asked.asked
        cause, asker, consultant = asked.cause, asked.asker, asked.consultant
        with self._tracing.consultation(cause, asker, consultant, round(waited * 1000)) as span:
            asked.span = span
            self._asker_by_consultant[consultant] = asker
            try:
                yield span
            finally:
                del self._asker_by_consultant[consultant]

    def _place(self, asked: Consultation, position: int) -> None:
        if position == asked.position:
            return
        asked.position = position
        self._post(
            ConsultationAsked(
                consultation=asked.number,
                asker=asked.asker,
                consultant=asked.consultant,
                title=asked.title,
                position=position,
            )
        )

    async def _answer(
        self, asked: Consultation, reason: TurnEndReason, reply: str, why: str | None
    ) -> None:
        if self._held:
            return
        del self._pending[asked.number]
        span = current_span()
        span.set_attributes({AttributeKey.CONSULTATION_OUTCOME: reason})
        if why is None:
            self._replied(asked.saved, reply, span)
        else:
            self._interrupted(asked.saved, why, span)
        await self._save()

    def _replied(self, asked: SavedConsultation, reply: str, cause: Span) -> None:
        self._post(_answered(asked, reply))
        message = reply_message(asked.consultant, asked.title, asked.number, reply)
        self._deliver(asked.asker, message, cause)

    def _interrupted(self, asked: SavedConsultation, why: str, cause: Span | None) -> None:
        self._post(_answered(asked, "", why))
        message = interrupted_message(asked.consultant, asked.title, why)
        self._deliver(asked.asker, message, cause)

    def _deliver(self, asker: str, message: str, cause: Span | None) -> None:
        seat = self._seats(asker)
        if seat is not None:
            seat.deliver(message, cause)


def _answered(asked: SavedConsultation, reply: str, why: str | None = None) -> ConsultationAnswered:
    return ConsultationAnswered(
        consultation=asked.number,
        asker=asked.asker,
        consultant=asked.consultant,
        title=asked.title,
        reply=reply,
        interrupted=why,
    )


def _request(asked: Consultation, recent: int) -> ApprovalRequested:
    return ApprovalRequested(
        consultation=asked.number,
        asker=asked.asker,
        consultant=asked.consultant,
        title=asked.title,
        asked=recent,
    )


def _decided(consultation: int, decision: ApprovalDecision) -> ApprovalDecided:
    return ApprovalDecided(consultation=consultation, decision=decision)
