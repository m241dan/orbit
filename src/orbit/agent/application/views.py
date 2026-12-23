from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import NotRequired, TypedDict, Unpack

from orbit.agent.application.connection import Connections, SessionConnection
from orbit.agent.application.keeper import SessionKeeper
from orbit.agent.application.outbox import Outbox, PairsRead, Shown
from orbit.agent.application.session_state import SessionStates
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.storage_halt import StorageHalt
from orbit.agent.application.takeover import Takeover
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.sessions import (
    SessionRecord,
    check_addressed_session,
    missing_message,
    not_active_message,
    session_name,
    summarize,
    viewed_refusal,
)
from orbit.protocol import (
    NOT_ACTIVE,
    PLANNER,
    PLANNER_LANE,
    UNKNOWN,
    WORK_LANE,
    ActivateSession,
    ApprovalRequested,
    Attach,
    BusyLane,
    Command,
    DeleteReport,
    DeleteSession,
    EventEnvelope,
    HabitatChanged,
    History,
    ListReports,
    MergeHold,
    NewSession,
    PairChanged,
    PlannerDepth,
    RenameSession,
    ResumeStorage,
    ReviewStatus,
    RunningAgent,
    SessionRef,
    SessionSummary,
    Settings,
    ShowReport,
    Snapshot,
    StepState,
    TaskState,
    ToolCallHeld,
    Usage,
)

VIEW_COMMANDS = (
    Attach,
    ActivateSession,
    NewSession,
    History,
    RenameSession,
    DeleteSession,
    ResumeStorage,
    ListReports,
    ShowReport,
    DeleteReport,
)


class SessionParts(TypedDict):
    session: SessionSummary
    settings: Settings
    role_settings: dict[str, Settings]
    planner_depth: NotRequired[PlannerDepth | None]
    planner_depth_in_effect: NotRequired[PlannerDepth]
    planner_depth_default: NotRequired[PlannerDepth]
    busy: dict[BusyLane, bool]
    tasks: tuple[TaskState, ...]
    steps: tuple[StepState, ...]
    steps_title: NotRequired[str]
    steps_output: NotRequired[str]
    review: ReviewStatus | None
    agents: tuple[RunningAgent, ...]
    approvals: NotRequired[tuple[ApprovalRequested, ...]]
    tool_calls: NotRequired[tuple[ToolCallHeld, ...]]
    transcript: tuple[EventEnvelope, ...]
    transcript_unread: NotRequired[str]
    active: NotRequired[bool]
    viewers: int
    role_spent: NotRequired[dict[str, Usage]]
    caused_spent: NotRequired[dict[str, dict[str, Usage]]]
    merge_holds: NotRequired[tuple[MergeHold, ...]]
    waiting_to_merge: NotRequired[tuple[str, ...]]


@dataclass(frozen=True)
class ViewParts:
    keeper: SessionKeeper
    events: Outbox
    connections: Connections
    states: SessionStates
    settings: SessionSettings
    live: Callable[[], Awaitable[Shown]]
    halt: StorageHalt
    takeover: Takeover
    habitat: Callable[[], HabitatChanged | None]
    pairs: Callable[[], Awaitable[PairsRead]]


class SessionViews:
    def __init__(self, parts: ViewParts) -> None:
        self._parts = parts
        self._deleted: set[str] = set()

    async def attach(self, connection: SessionConnection, session_id: str) -> None:
        """Have ``connection`` view the session ``session_id`` and publish its snapshot to it.
        Raises :class:`Refused` for a session there's none of or that's unreadable; nothing
        changes if the saved sessions can't be listed, which is reported."""
        parts = self._parts
        record = None if session_id == parts.keeper.id else await parts.keeper.saved(session_id)
        if session_id in self._deleted:
            raise Refused(UNKNOWN, missing_message(session_id))
        if session_id == parts.keeper.id:
            await self._attach_live(connection)
            return
        if record is None:
            return
        connection.attach(SessionRef(id=record.id, name=record.name))
        await self._show(record, [connection], attaching=True)
        parts.states.check()

    async def _attach_live(self, connection: SessionConnection) -> None:
        connection.attach(None)
        await (await self._parts.live()).publish(self._parts.events.put)

    def switching(self, kept: bool) -> None:
        self._parts.connections.activate(self.open_session() if kept else None)

    async def activated(self, left: str) -> None:
        """Publish its read-only view to each connection but the one asking still attached to the
        session ``left``; nothing if it's open again by then or can't be read, which is reported."""
        parts = self._parts
        viewers = parts.connections.others_attached(left)
        record = await parts.keeper.saved(left) if viewers else None
        if record is not None:
            await self._show(record, viewers)

    async def _show(
        self, record: SessionRecord, viewers: list[SessionConnection], attaching: bool = False
    ) -> None:
        """Publish the read-only view of ``record`` to each of the ``viewers`` still attached to
        it once it's read. If it's open again by then, those still ``attaching`` view it live
        instead, as the switch published its snapshot only to those listening."""
        view = await self._view(record)
        still = attached_to(record.id, viewers)
        if record.id == self._parts.keeper.id:
            for connection in still if attaching else []:
                await self._attach_live(connection)
            return
        for connection in still:
            await view.publish(connection.publish_here)

    def open_session(self) -> SessionRef:
        keeper = self._parts.keeper
        return SessionRef(id=keeper.id, name=keeper.name)

    def check_addressed(self, connection: SessionConnection, session: str | None) -> None:
        viewing = None if connection.viewing is None else connection.viewing.id
        check_addressed_session(session, viewing, self._parts.keeper.id)

    def admit(self, connection: SessionConnection, command: Command) -> None:
        viewing = connection.viewing
        if viewing is None or isinstance(command, VIEW_COMMANDS):
            return
        raise Refused(NOT_ACTIVE, not_active_message(viewing.name, self._parts.keeper.name))

    async def check_deletable(self, session_id: str) -> None:
        """Refuse deleting the session ``session_id`` as ``busy`` while other connections view
        it; the open session is left for the keeper to refuse."""
        parts = self._parts
        viewers = parts.connections.others_viewing(session_id)
        if session_id == parts.keeper.id or viewers == 0:
            return
        summaries = await parts.keeper.summaries()
        name = next((s.name for s in summaries if s.id == session_id), session_id)
        raise viewed_refusal(name, viewers)

    async def deleted(self, session_id: str) -> None:
        parts = self._parts
        self._deleted.add(session_id)
        moved = parts.connections.attached(session_id)
        for connection in moved:
            connection.attach(None)
        if moved:
            live = await parts.live()
            for connection in [c for c in moved if c.attached is None]:
                await live.publish(connection.publish_here)
        parts.states.check()

    def renamed(self, session_id: str, name: str) -> None:
        named = session_name(name)
        assert named is not None
        self._parts.connections.renamed(SessionRef(id=session_id, name=named))

    async def read_pairs(self) -> PairsRead:
        return await self._parts.pairs()

    def snapshot(self, pairs: tuple[PairChanged, ...], **session: Unpack[SessionParts]) -> Snapshot:
        parts = self._parts
        choices, ids = parts.settings.choices()
        return Snapshot(
            model_choices=choices,
            model_ids=ids,
            storage_halt=parts.halt.message,
            read_only=parts.takeover.read_only,
            ownership_offered=parts.takeover.offered,
            open_session=self.open_session(),
            habitat=parts.habitat(),
            pairs=pairs,
            **session,
        )

    async def _view(self, record: SessionRecord) -> Shown:
        parts = self._parts
        pairs = await self.read_pairs()
        transcript = await parts.events.transcript(record.id)
        view = self.snapshot(
            pairs.pairs,
            session=summarize(record),
            settings=record.role_settings.get(PLANNER, Settings()),
            role_settings=dict(record.role_settings),
            planner_depth=record.planner_depth,
            planner_depth_in_effect=parts.settings.resolve_depth(record.planner_depth),
            planner_depth_default=parts.settings.depth_default,
            busy={WORK_LANE: False, PLANNER_LANE: False},
            tasks=record.tasks,
            steps=(),
            review=None,
            agents=(),
            transcript=transcript.events,
            transcript_unread=transcript.unread,
            active=False,
            viewers=parts.states.of(record.id).viewers,
            role_spent=record.role_spent,
            caused_spent=record.caused_spent,
        )
        return Shown(view, transcript.error, pairs.error)


def attached_to(session_id: str, connections: list[SessionConnection]) -> list[SessionConnection]:
    return [c for c in connections if c.attached_id == session_id]
