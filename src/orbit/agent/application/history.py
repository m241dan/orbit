from orbit.agent.application.keeper import SessionKeeper
from orbit.agent.application.outbox import Outbox
from orbit.agent.domain.board import TaskBoard, refuse_missing
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.sessions import missing_message
from orbit.agent.domain.task_briefs import find_started
from orbit.protocol import (
    UNKNOWN,
    History,
    HistoryPage,
    ShowTask,
    TaskShown,
    TaskState,
)


class SessionHistory:
    def __init__(self, keeper: SessionKeeper, events: Outbox, board: TaskBoard) -> None:
        self._keeper = keeper
        self._events = events
        self._board = board

    async def page(self, command: History) -> HistoryPage:
        """Raises :class:`Refused` for a session that isn't this workspace's, and
        :class:`ReadFailed` when the log can't be read."""
        session_id = command.session
        tasks = await self._read_tasks(session_id)
        read = await self._events.history(
            session_id, command.before_seq, command.limit, command.role
        )
        started = find_started(read.events)
        return HistoryPage(
            session=session_id,
            events=read.events,
            more=read.end == "more",
            trimmed=read.end == "trimmed",
            tasks=tuple(state for state in tasks if state.id in started),
            role=command.role,
        )

    async def show_task(self, command: ShowTask) -> TaskShown:
        """Raises :class:`Refused` for a session or a task there's none of."""
        tasks = await self._read_tasks(command.session)
        found = next((state for state in tasks if state.id == command.task), None)
        if found is None:
            raise refuse_missing(command.task)
        return TaskShown(session=command.session, task=found)

    async def _read_tasks(self, session_id: str) -> tuple[TaskState, ...]:
        if session_id == self._keeper.id:
            return self._board.tasks
        record = await self._keeper.saved(session_id)
        if record is None:
            raise Refused(UNKNOWN, missing_message(session_id))
        return record.tasks
