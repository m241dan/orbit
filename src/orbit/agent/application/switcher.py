import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol, assert_never

from orbit.agent.application.connection import to_everyone
from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.keeper import (
    ALREADY_OPEN,
    AlreadyOpen,
    Contents,
    Left,
    Opened,
    SessionKeeper,
)
from orbit.agent.application.outbox import EventSink, Shown
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.tool_call_approvals import ToolCallApprovals
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.activity import Activity, switch_refusal
from orbit.agent.domain.autopilot import NO_AUTO, AutoState
from orbit.agent.domain.board import interrupted
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.reviews import LaneSnapshot, PlannerSnapshot
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.sessions import (
    EMPTY_NAME,
    SavedParked,
    SavedWaiting,
    SessionRecord,
    drop_removed_tasks,
    dropped_notes,
    load_autopilot,
    load_planner_notes,
    resumed_notes,
    reviews_cancelled_at_upgrade,
    session_name,
    unreviewed_notes,
)
from orbit.protocol import (
    BUSY,
    INVALID,
    ActivateSession,
    DeleteSession,
    Event,
    NewSession,
    Notice,
    RenameSession,
    SessionSummary,
    TaskState,
    Usage,
    WorkspaceEntry,
)

NO_REVIEWS = LaneSnapshot(planner=PlannerSnapshot())

SessionCommand = ActivateSession | NewSession | RenameSession | DeleteSession


def _stopped(saved: Sequence[TaskState], now: Sequence[TaskState]) -> list[str]:
    return [task.id for task, was in zip(now, saved, strict=True) if task != was]


class AutoHolder(Protocol):
    @property
    def state(self) -> AutoState: ...

    def restore(self, state: AutoState) -> None: ...


class _NoAuto:
    @property
    def state(self) -> AutoState:
        return NO_AUTO

    def restore(self, state: AutoState) -> None: ...


@dataclass(frozen=True)
class SwitchParts:
    """``switching`` is called once a switch is no longer refused, just before the session open is
    another, with whether the session left stays saved."""

    keeper: SessionKeeper
    tasks: Tasks
    seats: ConversationSeats
    lane: ReviewLane | None
    work: WorkLane
    activity: Callable[[], Activity]
    snapshot: Callable[[datetime | None], Awaitable[Shown]]
    entry: Callable[[tuple[SessionSummary, ...]], WorkspaceEntry]
    broadcast: Callable[[WorkspaceEntry], Awaitable[None]]
    switching: Callable[[bool], None]
    tool_calls: ToolCallApprovals
    autopilot: AutoHolder = field(default_factory=_NoAuto)


class SessionSwitcher:
    """While ``picking``, no session was picked yet: what orbit adds to the one open carries over
    into the one picked."""

    def __init__(
        self,
        parts: SwitchParts,
        settings: SessionSettings,
        events: EventSink,
        picking: bool = False,
    ) -> None:
        self._parts = parts
        self._keeper = parts.keeper
        self._settings = settings
        self._events = events
        self._picking = picking
        self.spent = Usage()
        self.spend = RoleSpend()
        self._kept_reviews: LaneSnapshot | None = None
        self._adding = asyncio.Lock()
        self._under_way = 0
        self._settled = asyncio.Event()
        self._settled.set()

    def stay(self) -> None:
        """Note that the user works on in this session, so what orbit added stays in it."""
        self._picking = False

    async def handle(self, command: SessionCommand) -> None:
        match command:
            case ActivateSession() | NewSession():
                await self.activate(command)
            case RenameSession() | DeleteSession():
                await self.change_saved(command)
            case _:
                assert_never(command)

    async def activate(self, command: ActivateSession | NewSession) -> str | AlreadyOpen | None:
        """Returns the id of the session left if its lock was held, then let go of or, if no session
        was picked yet, deleted; :data:`ALREADY_OPEN` if the session named is the one open; or
        none."""
        async with self._switch():
            if isinstance(command, ActivateSession):
                return await self._open_session(command.session)
            return await self._new_session(command.name)

    @asynccontextmanager
    async def _switch(self) -> AsyncIterator[None]:
        async with self._adding:
            self._under_way += 1
            self._settled.clear()
        try:
            yield
        finally:
            self._under_way -= 1
            if not self._under_way:
                self._settled.set()

    async def between_switches[T](self, change: Callable[[], Awaitable[T]]) -> T:
        """Make ``change`` once no switch is under way, no other starting until it's made, so what
        it adds lands in the session open; returns what ``change`` returned."""
        async with self._adding:
            await self._settled.wait()
            return await change()

    async def entry(self) -> WorkspaceEntry:
        return self._parts.entry(await self._sessions())

    async def publish_catalog(self) -> None:
        await self._parts.broadcast(await self.entry())

    async def _to_everyone(self, event: Event) -> None:
        with to_everyone():
            await self._events.put(event)

    async def _sessions(self) -> tuple[SessionSummary, ...]:
        saved = await self._keeper.summaries()
        if any(summary.current for summary in saved):
            return saved
        return (self.summary(), *saved)

    def contents(self) -> Contents:
        """What the session holds now, to save; it takes the changes to the tasks' rows since this
        was last asked from the board."""
        lane, work = self._parts.lane, self._parts.work
        return Contents(
            role_settings=self._settings.roles,
            conversations=self._parts.seats.conversations,
            tasks=self._parts.tasks.board.tasks,
            waiting=work.waiting,
            habitat_wait=work.habitat_wait,
            parked=work.parked,
            reviews=lane.snapshot() if lane else self._kept_reviews,
            spent=self.spent,
            planner_notes=self._parts.seats.notes,
            planner_depth_notes=self._parts.seats.depth_notes,
            planner_depth=self._settings.depth,
            autopilot=self._parts.autopilot.state,
            consultations=self._parts.seats.consultations,
            last_consultation=self._parts.seats.last_consultation,
            last_tool_call=self._parts.tool_calls.last,
            last_task=self._parts.tasks.board.last_id,
            spend=self.spend,
            changed=self._parts.tasks.board.take_changes(),
        )

    async def save(self) -> None:
        await self._keeper.save(self.contents)

    async def change_saved(self, command: RenameSession | DeleteSession) -> bool:
        """Rename or delete a session and publish the catalog; returns whether it was. Raises
        :class:`Refused` for an empty name."""
        match command:
            case RenameSession(session_id=session_id, name=name):
                changed = await self._rename_session(session_id, name)
            case DeleteSession(session_id=session_id):
                changed = await self._keeper.delete_saved(session_id)
            case _:
                assert_never(command)
        await self.publish_catalog()
        return changed

    async def _rename_session(self, session_id: str, name: str) -> bool:
        named = session_name(name)
        if named is None:
            raise Refused(INVALID, EMPTY_NAME)
        if session_id != self._keeper.id:
            return await self._keeper.rename_saved(session_id, named)
        self._keeper.rename(named)
        await self.save()
        return True

    async def _open_session(self, session_id: str) -> str | AlreadyOpen | None:
        if session_id == self._keeper.id:
            return ALREADY_OPEN
        self._may_switch()
        async with self._leaving_consultations():
            opened = await self._keeper.open(session_id, self._load)
        if not isinstance(opened, Opened):
            await self._stay_consultations()
            return opened
        record = drop_removed_tasks(opened.record)
        tasks, count = interrupted(record.tasks, record.last_active)
        cancelled = reviews_cancelled_at_upgrade(record)
        stopped = [*_stopped(record.tasks, tasks), *cancelled]
        await self._switched(opened.left, stopped, record.last_active)
        notes = (
            *resumed_notes(record, count),
            *dropped_notes(opened.record),
            *unreviewed_notes(record, cancelled),
        )
        for note in notes:
            await self._events.put(Notice(message=note))
        return opened.left.id

    async def _new_session(self, name: str | None) -> str | None:
        self._may_switch()
        async with self._leaving_consultations():
            left = await self._keeper.renew(name, self._clear)
        await self._switched(left, (), None)
        return left.id

    @asynccontextmanager
    async def _leaving_consultations(self) -> AsyncIterator[None]:
        self._parts.tool_calls.decline_all()
        self._parts.seats.leave()
        try:
            await self.save()
            yield
        except BaseException:
            await self._stay_consultations()
            raise

    async def _stay_consultations(self) -> None:
        self._parts.seats.stay()
        await self.save()

    def _may_switch(self) -> None:
        refusal = switch_refusal(self._parts.activity())
        if refusal is not None:
            raise Refused(BUSY, refusal)

    def _load(self, saved: SessionRecord) -> None:
        self._may_switch()
        self._leaving()
        record = drop_removed_tasks(saved)
        tasks = interrupted(record.tasks, record.last_active)[0]
        self.spent = record.spent
        self.spend = RoleSpend(record.role_spent, record.caused_spent)
        self._settings.resume(record.role_settings, record.planner_depth)
        self._hold(tasks, record)

    def _clear(self) -> None:
        self._may_switch()
        self._leaving()
        self.spent = Usage()
        self.spend = RoleSpend()
        self._hold((), None)

    def _leaving(self) -> None:
        self._parts.switching(self._keeper.kept and not self._picking)

    def _hold(self, tasks: tuple[TaskState, ...], record: SessionRecord | None) -> None:
        parts = self._parts
        self._replace_board(tasks, record)
        if record is None:
            self._hold_waiting((), None, ())
        else:
            self._hold_waiting(record.waiting, record.habitat_wait, record.parked)
        if record is None:
            parts.seats.replace({})
            parts.tool_calls.replace(0)
            parts.autopilot.restore(NO_AUTO)
        else:
            parts.tool_calls.replace(record.last_tool_call)
            parts.autopilot.restore(load_autopilot(record))
            parts.seats.replace(
                record.conversations,
                load_planner_notes(record),
                record.consultations,
                record.last_consultation,
            )
        reviews = record.reviews if record else None
        if parts.lane is not None:
            parts.lane.load(reviews or NO_REVIEWS)
        self._kept_reviews = reviews

    def _hold_waiting(
        self,
        waiting: tuple[SavedWaiting, ...],
        habitat_wait: HabitatWait | None,
        parked: tuple[SavedParked, ...],
    ) -> None:
        self._parts.work.reset(waiting, habitat_wait, parked)

    def _replace_board(self, tasks: tuple[TaskState, ...], record: SessionRecord | None) -> None:
        board = self._parts.tasks.board
        carried = board.tasks if self._picking else ()
        board.restore(tasks, record.last_task if record else 0)
        for state in carried:
            board.append(state)

    async def _switched(
        self, left: Left, stopped: Collection[str], last_active: datetime | None
    ) -> None:
        parts = self._parts
        discard, self._picking = self._picking, False
        await self._keeper.leave(left, discard)
        await parts.seats.close_retired()
        if parts.lane is not None:
            await parts.lane.end_interrupted(stopped)
        await parts.tasks.changed_elsewhere()
        await self.publish_catalog()
        await (await parts.snapshot(last_active)).publish(self._to_everyone)
        await parts.seats.settle()
        if parts.lane is not None:
            await parts.lane.note_pause()
        parts.work.release()
        await parts.work.recheck_habitat()

    def summary(self, last_active: datetime | None = None) -> SessionSummary:
        return self._keeper.summary(self._parts.tasks.board.tasks, self.spent, last_active)
