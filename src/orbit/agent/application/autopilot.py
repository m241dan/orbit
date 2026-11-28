"""The planner's auto depth carried out: as a planner turn ends, orbit accepts the drafts it
proposed and starts the work lane, through the work commands, so their gates apply."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from orbit.agent.domain.autopilot import (
    AcceptDrafts,
    AutoStart,
    EndedTurn,
    decide_drafts,
    word_accepted,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.usage_limits import Paused
from orbit.protocol import (
    PLANNER,
    QUEUED_UNTIL_OWNED,
    AcceptTask,
    Disposition,
    Event,
    Notice,
    PlannerDepth,
    RunTasks,
)

AUTO_COMMAND_ID = "auto"
"""The id the commands the auto depth sends are handled under."""

HandleCommand = Callable[[AcceptTask | RunTasks, str], Awaitable[Disposition]]
"""Handles a work command, given its id, as the work commands do: returns whether it ran or was
queued, and raises :class:`Refused` to refuse it."""


class WorkLaneState(Protocol):
    """What the auto depth asks of the work lane: whether its run is going, and why it's
    paused, if it is."""

    @property
    def running(self) -> bool: ...

    @property
    def paused(self) -> Paused | None: ...


@dataclass(frozen=True)
class AutopilotParts:
    """What the auto depth works with: the session's ``board``, ``handle``, which handles the
    work commands, the work lane's state in ``lane``, ``depth``, the planner's depth in effect,
    ``check``, which refuses work by raising :class:`Refused` while the session is halted, and
    ``post``, which publishes an event."""

    board: TaskBoard
    handle: HandleCommand
    lane: WorkLaneState
    depth: Callable[[], PlannerDepth]
    check: Callable[[], None]
    post: Callable[[Event], Awaitable[None]]


class Autopilot:
    """Carries out the auto depth for one session, from ``parts``: as a planner turn completes
    at ``auto``, it accepts the drafts that turn proposed that are still drafts and starts the
    work lane as ``RunTasks`` does, or leaves them joining the run going, or waiting for the
    lane's pause to end; a turn that didn't complete leaves its drafts, saying why. A refusal is
    said as a notice, and the drafts not accepted stay drafts."""

    def __init__(self, parts: AutopilotParts) -> None:
        self._parts = parts

    async def turn_ended(self, turn: EndedTurn) -> None:
        """Act on ``turn``, which just ended, as the auto depth says."""
        drafts = {state.id for state in self._parts.board.drafts_of(PLANNER)}
        decision = decide_drafts(turn, self._parts.depth(), drafts)
        if isinstance(decision, AcceptDrafts):
            await self._accept(decision.task_ids)
        elif decision.notice is not None:
            await self._parts.post(Notice(message=decision.notice))

    async def _accept(self, task_ids: tuple[str, ...]) -> None:
        """Accept the drafts ``task_ids`` and start the run, saying so, or saying the refusal
        that stopped either."""
        try:
            self._parts.check()
            for task_id in task_ids:
                await self._parts.handle(AcceptTask(task_id=task_id), AUTO_COMMAND_ID)
            start = await self._start()
        except Refused as refusal:
            await self._parts.post(Notice(message=refusal.message))
            return
        await self._parts.post(Notice(message=word_accepted(len(task_ids), start)))

    async def _start(self) -> AutoStart:
        """Start the run as ``RunTasks`` does, unless it's going or paused; returns what became
        of it."""
        lane = self._parts.lane
        if lane.running:
            return "joined"
        if lane.paused is not None:
            return "paused"
        disposition = await self._parts.handle(RunTasks(), AUTO_COMMAND_ID)
        return "queued" if disposition == QUEUED_UNTIL_OWNED else "started"
