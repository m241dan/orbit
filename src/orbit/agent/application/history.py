from typing import assert_never

from orbit.agent.application.keeper import (
    DeletedSession,
    LiveSession,
    SavedSession,
    SessionKeeper,
    Unlisted,
)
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

    async def page(self, command: History) -> HistoryPage | None:
        """None when the sessions can't be listed, which is reported. Raises :class:`Refused` for
        a session that isn't this workspace's, and :class:`ReadFailed` when the log can't be
        read."""
        session_id = command.session
        tasks = await self._read_tasks(session_id)
        if tasks is None:
            return None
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

    async def show_task(self, command: ShowTask) -> TaskShown | None:
        """None when the sessions can't be listed, which is reported. Raises :class:`Refused` for
        a session or a task there's none of."""
        tasks = await self._read_tasks(command.session)
        if tasks is None:
            return None
        found = next((state for state in tasks if state.id == command.task), None)
        if found is None:
            raise refuse_missing(command.task)
        return TaskShown(session=command.session, task=found)

    async def _read_tasks(self, session_id: str) -> tuple[TaskState, ...] | None:
        found = await self._keeper.find_session(session_id)
        match found:
            case LiveSession():
                return self._board.tasks
            case SavedSession(record=record):
                return record.tasks
            case Unlisted():
                return None
            case DeletedSession():
                raise Refused(UNKNOWN, missing_message(session_id))
            case _:
                assert_never(found)
