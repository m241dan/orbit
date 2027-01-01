from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import assert_never

from orbit.agent.application.connection import Connections, SessionConnection
from orbit.agent.application.keeper import (
    DeletedSession,
    LiveSession,
    SavedSession,
    SessionKeeper,
    Unlisted,
)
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
    Attach,
    Command,
    DeleteReport,
    DeleteSession,
    HabitatChanged,
    History,
    ListReports,
    NewSession,
    RenameSession,
    ResumeStorage,
    ScenarioChanged,
    SessionRef,
    Settings,
    ShowFinding,
    ShowReport,
    ShowScenario,
    ShowTask,
    Snapshot,
)

VIEW_COMMANDS = (
    Attach,
    ActivateSession,
    NewSession,
    History,
    ShowTask,
    RenameSession,
    DeleteSession,
    ResumeStorage,
    ListReports,
    ShowReport,
    DeleteReport,
    ShowScenario,
    ShowFinding,
)


@dataclass(frozen=True)
class WorkspaceView:
    model_choices: tuple[str, ...]
    model_ids: dict[str, str]
    storage_halt: str | None
    read_only: bool
    ownership_offered: bool
    open_session: SessionRef
    habitat: HabitatChanged | None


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
    scenarios: Callable[[str], Awaitable[tuple[ScenarioChanged, ...]]]


class SessionViews:
    def __init__(self, parts: ViewParts) -> None:
        self._parts = parts

    async def attach(self, connection: SessionConnection, session_id: str) -> None:
        """Have ``connection`` view the session ``session_id`` and publish its snapshot to it.
        Raises :class:`Refused` for a session there's none of or that's unreadable; nothing
        changes if the saved sessions can't be listed, which is reported."""
        found = await self._parts.keeper.find_session(session_id)
        match found:
            case LiveSession():
                await self._attach_live(connection)
            case SavedSession(record=record):
                connection.attach(SessionRef(id=record.id, name=record.name))
                await self._show(record, [connection], attaching=True)
                self._parts.states.check()
            case Unlisted():
                pass
            case DeletedSession():
                raise Refused(UNKNOWN, missing_message(session_id))
            case _:
                assert_never(found)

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
        found = await parts.keeper.find_session(left) if viewers else None
        if isinstance(found, SavedSession):
            await self._show(found.record, viewers)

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

    def read_workspace(self) -> WorkspaceView:
        parts = self._parts
        choices, ids = parts.settings.choices()
        return WorkspaceView(
            model_choices=choices,
            model_ids=ids,
            storage_halt=parts.halt.message,
            read_only=parts.takeover.read_only,
            ownership_offered=parts.takeover.offered,
            open_session=self.open_session(),
            habitat=parts.habitat(),
        )

    async def _view(self, record: SessionRecord) -> Shown:
        parts = self._parts
        pairs = await self.read_pairs()
        scenarios = await parts.scenarios(record.id)
        transcript = await parts.events.transcript(record.id)
        workspace = self.read_workspace()
        view = Snapshot(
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
            model_choices=workspace.model_choices,
            model_ids=workspace.model_ids,
            storage_halt=workspace.storage_halt,
            read_only=workspace.read_only,
            ownership_offered=workspace.ownership_offered,
            open_session=workspace.open_session,
            habitat=workspace.habitat,
            pairs=pairs.pairs,
            scenarios=scenarios,
        )
        return Shown(view, transcript.error, pairs.error)


def attached_to(session_id: str, connections: list[SessionConnection]) -> list[SessionConnection]:
    return [c for c in connections if c.attached_id == session_id]
