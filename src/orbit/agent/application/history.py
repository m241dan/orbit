from orbit.agent.application.keeper import SessionKeeper
from orbit.agent.application.outbox import Outbox
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.sessions import missing_message
from orbit.protocol import UNKNOWN, History, HistoryPage


class SessionHistory:
    def __init__(self, keeper: SessionKeeper, events: Outbox) -> None:
        self._keeper = keeper
        self._events = events

    async def page(self, command: History) -> HistoryPage:
        """Raises :class:`Refused` for a session that isn't this workspace's, and
        :class:`ReadFailed` when the log can't be read."""
        session_id = command.session
        if not await self._known(session_id):
            raise Refused(UNKNOWN, missing_message(session_id))
        read = await self._events.history(
            session_id, command.before_seq, command.limit, command.role
        )
        return HistoryPage(
            session=session_id,
            events=read.events,
            more=read.end == "more",
            trimmed=read.end == "trimmed",
            role=command.role,
        )

    async def _known(self, session_id: str) -> bool:
        if session_id == self._keeper.id:
            return True
        return any(summary.id == session_id for summary in await self._keeper.summaries())
