import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from functools import partial
from typing import Literal, Protocol

from orbit.agent.application.approvals import Timer
from orbit.agent.application.closing import close_all
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.lanes import TurnSlot
from orbit.agent.application.outbox import EventSink
from orbit.agent.application.planner import Consult, PlannerChat
from orbit.agent.application.planner_trace import PlannerTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.depth_notes import (
    NO_PLANNER_NOTES,
    DepthNotes,
    PlannerNotes,
    drop_depth_notes,
)
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.role_runtimes import check_model
from orbit.agent.domain.roles import Role, disabled_note
from orbit.agent.domain.runtimes import not_running
from orbit.agent.domain.sessions import (
    SavedConversation,
    runtime_changed,
    runtime_changed_message,
)
from orbit.agent.domain.uploads import AttachedPath
from orbit.protocol import (
    BUSY,
    INVALID,
    NOT_CONFIGURED,
    PLANNER,
    PLANNER_LANE,
    BusyChanged,
    BusyLane,
    ConversationReset,
    ErrorOccurred,
    Event,
    Notice,
    PlannerDepth,
    Settings,
    TurnEndReason,
)
from orbit.tracing import Span, current_span

NO_PLANNER_MESSAGE = "Planning needs a planner role."
ROLE_KEPT = "Kept the planner's role, as the config is invalid"


def busy_reset(role: str) -> str:
    return f"The {role} is answering; press ctrl+x to stop it first."


def nothing_to_reset(role: str) -> str:
    return f"The {role} has no conversation to reset."


PLANNER_BUSY_RESET = busy_reset(PLANNER)
NOTHING_TO_RESET = nothing_to_reset(PLANNER)


def _unplaced(position: int) -> None: ...


async def _unanswered(reason: TurnEndReason, reply: str, why: str | None) -> None: ...


class Attach(Protocol):
    """Stores the files a message carries, once its turn can be taken, and removes them again
    if the turn is refused after all."""

    async def store(self) -> tuple[AttachedPath, ...]:
        """Store the files, returning the paths the turn names. Raises :class:`Refused` when
        they can't be taken or stored, having stored nothing."""
        ...

    async def discard(self) -> None: ...


class _NoFiles:
    async def store(self) -> tuple[AttachedPath, ...]:
        return ()

    async def discard(self) -> None:
        pass


NO_FILES: Attach = _NoFiles()


def _under(span: Span) -> Callable[[], AbstractContextManager[Span]]:
    return lambda: nullcontext(span)


TurnSource = Literal["message", "consultation", "replies", "carry_on"]

_REPORTED_SOURCES: frozenset[TurnSource] = frozenset({"message", "replies", "carry_on"})


@dataclass(frozen=True)
class WaitingTurn:
    text: str
    settings: Settings
    opened: Callable[[], AbstractContextManager[Span]]
    answered: Callable[[TurnEndReason, str, str | None], Awaitable[None]] = _unanswered
    placed: Callable[[int], None] = _unplaced
    links: tuple[Span, ...] = ()
    root: bool = False
    source: TurnSource = "consultation"
    attached: tuple[AttachedPath, ...] = ()


@dataclass(frozen=True)
class SeatHooks:
    save: Callable[[], Awaitable[None]]
    use: Callable[[], None]
    step_names: Callable[[], tuple[str, ...]]
    check: Callable[[], None]
    tracing: PlannerTracing
    settings: Callable[[str], Settings]
    halted: Callable[[], bool]
    ended: Callable[[EndedTurn], Awaitable[None]]
    timer: Timer = field(default_factory=Timer)


def _unwatched(lane: BusyLane) -> None: ...


class SeatLanes:
    """The turn slots of the seats' lanes, posting through ``post``: one for each lane, shared
    by every seat in it, so a lane runs one turn at a time; ``freed`` is told each lane that's
    free again."""

    def __init__(
        self, post: Callable[[Event], None], freed: Callable[[BusyLane], None] = _unwatched
    ) -> None:
        self._post = post
        self._freed = freed
        self._slots: dict[BusyLane, TurnSlot] = {}

    def slot(self, lane: BusyLane) -> TurnSlot:
        if lane not in self._slots:
            slot = TurnSlot(lane, f"The {lane} lane is busy.", self._post)
            slot.freed = partial(self._freed, lane)
            self._slots[lane] = slot
        return self._slots[lane]


@dataclass(frozen=True)
class SeatParts:
    desk: AgentDesk
    tasks: Tasks
    events: EventSink
    hooks: SeatHooks
    lanes: SeatLanes | None = None
    consult: Consult | None = field(default=None, compare=False)


class PlannerSeat:
    """The seat of the planner, or of another conversational ``role``, working with ``parts``;
    its turns run one at a time with the other seats' in its lane.

    Turns it didn't ask for, and messages sent while one runs or waits, wait in its line; the
    messages delivered to it wait for one turn after the line.
    """

    def __init__(self, parts: SeatParts, role: str = PLANNER) -> None:
        self._desk = parts.desk
        self._tasks = parts.tasks
        self._events = parts.events
        self._hooks = parts.hooks
        self._consult = parts.consult
        self._name = role
        self._line: list[WaitingTurn] = []
        self._unheard_messages: list[tuple[str, Span | None]] = []
        self._turn_waited = False
        self._turn_source: TurnSource = "message"
        self._holding_turns = False
        self._planner = self._chat()
        self._planners_to_close: list[PlannerChat] = []
        self._kept_conversation: SavedConversation | None = None
        self._kept_notes = NO_PLANNER_NOTES
        self._stale_conversation: SavedConversation | None = None
        found = self._role()
        self._lane: BusyLane = found.lane if found else PLANNER_LANE
        lanes = parts.lanes or SeatLanes(parts.events.put_nowait)
        self._turns = lanes.slot(self._lane)
        self._refusal = f"The {role} is already answering."
        self._turn: asyncio.Task[object] | None = None

    @property
    def lane(self) -> BusyLane:
        return self._lane

    @property
    def disabled(self) -> bool:
        role = self._role()
        return role is not None and not role.enabled

    @property
    def moved(self) -> str | None:
        if self._stale_conversation is None or self._planner is None:
            return None
        return self._moved(self._stale_conversation, self._planner.runtime).message

    @property
    def running(self) -> bool:
        return self._turn is not None and not self._turn.done()

    @property
    def carrying_on(self) -> bool:
        running = self.running and self._turn_source == "carry_on"
        return running or any(turn.source == "carry_on" for turn in self._line)

    @property
    def has_unheard(self) -> bool:
        return bool(self._unheard_messages)

    @property
    def turn(self) -> asyncio.Task[object] | None:
        return self._turn

    @property
    def conversation(self) -> SavedConversation | None:
        if self._planner is None or self._stale_conversation is not None:
            return self._kept_conversation
        handle = self._planner.conversation_id
        if handle is None:
            return None
        return SavedConversation(runtime=self._planner.runtime, handle=handle)

    @property
    def notes(self) -> tuple[str, ...]:
        return self._planner.notes if self._planner else self._kept_notes.notes

    @property
    def depth_notes(self) -> DepthNotes:
        if self._planner is None or self._stale_conversation is not None:
            return self._kept_notes.depth
        return self._planner.depth_notes

    def _chat(self) -> PlannerChat | None:
        role = self._role()
        if role is None or not role.enabled:
            return None
        chat = PlannerChat(self._desk, self._tasks, self._hooks.step_names, self._name)
        if self._consult is not None:
            chat.consult = self._consult
        return chat

    def _role(self) -> Role | None:
        return self._desk.agents.roles.get(self._name)

    def _absent(self) -> Refused:
        message = disabled_note(self._name) if self.disabled else NO_PLANNER_MESSAGE
        return Refused(NOT_CONFIGURED, message)

    def tell(self, note: str) -> None:
        if self._planner is not None:
            self._planner.tell(note)

    def change_depth(self, depth: PlannerDepth) -> None:
        if self._planner is not None:
            self._planner.change_depth(depth)

    @property
    def has_conversation(self) -> bool:
        return self._planner is not None and self._has_conversation(self._planner)

    async def submit(self, text: str, settings: Settings, attach: Attach = NO_FILES) -> None:
        """Start a turn of the planner's conversation on ``text`` with ``settings``, naming the
        files ``attach`` stores, or put it in the seat's line.

        Raises :class:`Refused` without a planner, while the conversation opened is from another
        runtime than its role's, while its lane is busy, once the session is halted, or as
        ``attach`` refuses, freeing the prompt and having ``attach`` remove the files stored.
        """
        await self._ready()
        self._hooks.use()
        await self._hooks.save()
        self._hooks.check()
        attached = await self._attach(attach)
        try:
            await self._take(text, settings, attached)
        except Refused:
            await attach.discard()
            raise

    async def _take(
        self, text: str, settings: Settings, attached: tuple[AttachedPath, ...]
    ) -> None:
        planner = await self._ready()
        parent = current_span()
        turn = WaitingTurn(text, settings, _under(parent), source="message", attached=attached)
        if self._waiting():
            self.wait(turn)
            return
        work = self._answer(planner, turn, parent)
        self._turn = await self._turns.start(work, self._refusal)
        self._turn_waited, self._turn_source = False, turn.source

    async def _attach(self, attach: Attach) -> tuple[AttachedPath, ...]:
        try:
            return await attach.store()
        except Refused:
            await self._free_prompt()
            raise

    async def _ready(self) -> PlannerChat:
        planner = self._planner
        if planner is None:
            refusal = self._absent()
        elif self._stale_conversation is not None:
            refusal = self._moved(self._stale_conversation, planner.runtime)
        else:
            return planner
        await self._free_prompt()
        raise refusal

    @property
    def settings(self) -> Settings:
        return self._hooks.settings(self._name)

    def _waiting(self) -> bool:
        return bool(self._line or self._unheard_messages) or (self.running and self._turn_waited)

    def wait(self, turn: WaitingTurn) -> None:
        self._line.append(turn)
        self.advance()
        self._place()

    def carry_on(self, note: str) -> None:
        self.wait(WaitingTurn(note, self.settings, _under(current_span()), source="carry_on"))

    def deliver(self, message: str, cause: Span | None) -> None:
        """Have the seat's role hear ``message`` in a turn after those in its line, with every
        other message delivered meanwhile."""
        self._unheard_messages.append((message, cause))
        self.advance()

    def advance(self) -> None:
        """Start the seat's next waiting turn, if it has one and its lane is free; none starts
        while the session is halted, until it's advanced again as the halt lifts."""
        planner = self._planner
        if planner is None or self._kept_waiting():
            return
        turn = self._next()
        if turn is None:
            return
        work = self._answer_waiting(planner, turn)
        self._turn = self._turns.begin(work, self._refusal)
        self._turn_waited, self._turn_source = True, turn.source
        turn.placed(1)
        self._place()

    def _kept_waiting(self) -> bool:
        return (
            self._holding_turns
            or self._stale_conversation is not None
            or self._turns.running
            or self._hooks.halted()
        )

    def hold(self) -> None:
        """Keep the turns waiting from starting, as the seat's turn stops, until
        :meth:`drop_waiting`."""
        self._holding_turns = True

    def drop_waiting(self) -> None:
        self._line, self._unheard_messages, self._holding_turns = [], [], False

    def _next(self) -> WaitingTurn | None:
        if self._line:
            return self._line.pop(0)
        if not self._unheard_messages:
            return None
        delivered, self._unheard_messages = self._unheard_messages, []
        text = "\n\n".join(message for message, _ in delivered)
        causes = tuple(cause for _, cause in delivered if cause is not None)
        opened = _under(current_span())
        return WaitingTurn(text, self.settings, opened, links=causes, root=True, source="replies")

    def _place(self) -> None:
        ahead = 1 if self.running else 0
        for position, turn in enumerate(self._line, start=1 + ahead):
            turn.placed(position)

    async def _answer_waiting(self, planner: PlannerChat, turn: WaitingTurn) -> TurnEndReason:
        with turn.opened() as parent:
            reason = await self._answer(planner, turn, parent)
            await turn.answered(reason, planner.reply, planner.interruption(reason))
        return reason

    async def _free_prompt(self) -> None:
        if not self._turns.running:
            await self._events.put(BusyChanged(busy=False, lane=self.lane))

    def _moved(self, stale: SavedConversation, runtime: str) -> Refused:
        return Refused(INVALID, runtime_changed_message(self._name, stale.runtime, runtime))

    async def _answer(self, planner: PlannerChat, turn: WaitingTurn, parent: Span) -> TurnEndReason:
        with self._hooks.tracing.turn(
            parent, planner.model(turn.settings), turn.links, root=turn.root
        ):
            reason = await planner.answer(turn.text, turn.settings, turn.attached)
        await self._hooks.save()
        if turn.source in _REPORTED_SOURCES:
            stop = planner.find_stop(reason)
            ended = EndedTurn(
                self._name,
                reason,
                planner.proposed,
                stop,
                planner.error,
                planner.runtime,
                planner.done,
            )
            await self._hooks.ended(ended)
        return reason

    def cancel(self) -> None:
        if self.running:
            self._turns.cancel()

    def replace(
        self, conversation: SavedConversation | None, notes: PlannerNotes = NO_PLANNER_NOTES
    ) -> None:
        """Have a new planner, carrying on ``conversation`` if there is one and still to hear
        ``notes``; the old one is closed by :meth:`close_retired`, once the switch is done."""
        if self._planner is not None:
            self._planners_to_close.append(self._planner)
        self._planner = self._chat()
        self._kept_conversation, self._kept_notes = conversation, notes
        self._stale_conversation = None
        if self._planner is not None:
            self._carry_on(self._planner, conversation, notes)

    def _carry_on(
        self, planner: PlannerChat, conversation: SavedConversation | None, notes: PlannerNotes
    ) -> None:
        if runtime_changed(conversation, planner.runtime):
            self._stale_conversation = conversation
        if conversation is not None and self._stale_conversation is None:
            planner.restore(conversation.handle, notes)
            return
        stale = self._stale_conversation is not None
        heard = notes.notes if stale else drop_depth_notes(notes.notes, notes.depth)
        for note in heard:
            planner.tell(note)

    async def close_retired(self) -> None:
        """Close the planners retired, the last retired first, each even if closing one before
        it fails; then those retired while they closed, until none are left."""
        retired, self._planners_to_close = self._planners_to_close, []
        if retired:
            await close_all([*(planner.close for planner in reversed(retired)), self.close_retired])

    async def reset(self) -> None:
        """End the planner's conversation, dropping the turns waiting to carry it on, then start
        the others waiting. Raises :class:`Refused` without a planner or while it answers."""
        if self._planner is None:
            raise self._absent()
        if self.running:
            raise Refused(BUSY, busy_reset(self._name))
        if not self._has_conversation(self._planner):
            await self._events.put(Notice(message=nothing_to_reset(self._name)))
        else:
            self.drop_carry_ons()
            await self._reread_role(self._desk)
            self.replace(None)
            await self.close_retired()
            await self._events.put(ConversationReset(agent=self._name))
            await self._hooks.save()
            self.advance()
            self._place()

    def drop_carry_ons(self) -> bool:
        line = self._line
        self._line = [turn for turn in line if turn.source != "carry_on"]
        return len(self._line) < len(line)

    def _has_conversation(self, planner: PlannerChat) -> bool:
        return planner.started or self._stale_conversation is not None

    async def _reread_role(self, desk: AgentDesk) -> None:
        read = desk.agents.planner_role
        if self._name != PLANNER:
            return
        role = read()
        if isinstance(role, ConfigError):
            await self._events.put(ErrorOccurred(code=INVALID, message=f"{ROLE_KEPT}: {role}"))
        elif (problem := _unusable(desk, role)) is not None:
            await self._events.put(ErrorOccurred(code=INVALID, message=f"{ROLE_KEPT}: {problem}"))
        else:
            desk.use_role(PLANNER, role)

    async def stop_turn(self) -> None:
        if self.running:
            await self._turns.close()

    async def close(self) -> None:
        if self._planner is not None:
            await self._planner.close()


def _unusable(desk: AgentDesk, role: Role) -> str | None:
    if role.runtime not in desk.agents.launchers:
        return not_running(role.runtime)
    try:
        check_model(PLANNER, role.model, desk.agents.models.get(role.runtime))
    except Refused as refusal:
        return refusal.message
    return None
