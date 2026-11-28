"""The planner's auto depth carried out: as a planner turn ends, orbit accepts the drafts it
proposed and starts the work lane, through the work commands, so their gates apply; a turn a
usage limit or an outage cut off waits, as runs do, then carries on."""

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from orbit.agent.application.lanes import Background
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.autopilot import (
    CARRY_ON_CANCELLED_NOTE,
    CARRYING_ON_NOTE,
    AcceptDrafts,
    AutoDecision,
    AutoStart,
    CarryOn,
    EndedTurn,
    LeaveDrafts,
    carry_on_note,
    decide_drafts,
    word_accepted,
    word_waiting,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.usage_limits import (
    Outages,
    Paused,
    RuntimeStop,
    limit_resume_time,
    outage_resume_time,
)
from orbit.protocol import (
    PLANNER,
    QUEUED_UNTIL_OWNED,
    AcceptTask,
    Disposition,
    Event,
    Notice,
    PlannerDepth,
    RunTasks,
    UsageChanged,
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


def _carry_on_nowhere(note: str) -> None:
    """Carry on no turn."""


def _fetch_no_usage() -> UsageChanged | None:
    """No usage fetched."""
    return None


@dataclass(frozen=True)
class AutopilotParts:
    """What the auto depth works with: the session's ``board``, ``handle``, which handles the
    work commands, the work lane's state in ``lane``, ``depth``, the planner's depth in effect,
    ``check``, which refuses work by raising :class:`Refused` while the session is halted,
    ``post``, which publishes an event, ``carry_on``, which has the planner hear a note in a
    turn of its own, ``pause``, which times its waits, ``usage``, the usage limits fetched last,
    if any, and each runtime's ``outages``, the runs' backoff its waits share."""

    board: TaskBoard
    handle: HandleCommand
    lane: WorkLaneState
    depth: Callable[[], PlannerDepth]
    check: Callable[[], None]
    post: Callable[[Event], Awaitable[None]]
    carry_on: Callable[[str], None] = _carry_on_nowhere
    pause: LimitPause = field(default_factory=LimitPause)
    usage: Callable[[], UsageChanged | None] = _fetch_no_usage
    outages: Outages = field(default_factory=Outages)


class Autopilot:
    """Carries out the auto depth for one session, from ``parts``: as a planner turn completes
    at ``auto``, it accepts the drafts that turn proposed that are still drafts and starts the
    work lane as ``RunTasks`` does, or leaves them joining the run going, or waiting for the
    lane's pause to end; a turn that didn't complete leaves its drafts, saying why. A refusal is
    said as a notice, and the drafts not accepted stay drafts.

    A turn a usage limit cut off waits until the reset, and one an outage cut off waits on the
    runs' backoff, then the planner carries on in a turn of its own; the cut-off turns' drafts
    are remembered until a turn completes, which accepts them with its own, or fails otherwise,
    which leaves them. One wait at a time: a message to the planner cancels it, as does
    :meth:`hold`, saying so, and :meth:`note_cancelled`, which ends it as a cancelled turn;
    :meth:`drop`, a depth changed away from ``auto`` and :meth:`close` drop it, with the
    drafts remembered."""

    def __init__(self, parts: AutopilotParts) -> None:
        self._parts = parts
        self._carried: tuple[str, ...] = ()  # The drafts of the cut-off turns carried on.
        self._wait = Background(PLANNER, parts.post)  # Waits to carry on a cut-off turn.
        self._waiting = False  # The wait hasn't ended yet.

    async def turn_ended(self, turn: EndedTurn) -> None:
        """Act on ``turn``, which just ended, as the auto depth says; another role's turn
        leaves the planner's drafts and wait as they are."""
        if turn.role != PLANNER:
            return
        drafts = {state.id for state in self._parts.board.drafts_of(PLANNER)}
        decision = decide_drafts(turn, self._parts.depth(), drafts, self._carried)
        self._carried = decision.task_ids if isinstance(decision, CarryOn) else ()
        await self._carry_out(decision, turn.error)

    async def _carry_out(self, decision: AutoDecision, error: str) -> None:
        """Do as ``decision`` says of a turn that ended, with ``error`` if it failed."""
        match decision:
            case AcceptDrafts(task_ids=task_ids):
                await self._accept(task_ids)
            case CarryOn(stop=stop):
                await self._wait_out(stop, error)
            case LeaveDrafts(notice=str(notice)):
                await self._parts.post(Notice(message=notice))

    def hear_message(self, role: str) -> None:
        """Cancel the wait, if ``role`` is the planner, as the user's message to it runs now
        instead; the drafts remembered are still accepted once a turn completes."""
        if role == PLANNER:
            self._forget()

    async def hold(self) -> None:
        """Cancel the wait, as the user stops the work, saying so if there was one."""
        if self._forget():
            await self._parts.post(Notice(message=CARRY_ON_CANCELLED_NOTE))

    async def note_cancelled(self, roles: Collection[str]) -> None:
        """End the wait as a cancelled turn, accepting nothing, if the user cancelled the turns
        of ``roles`` and the planner is among them."""
        if PLANNER in roles and self._forget():
            await self.turn_ended(EndedTurn(PLANNER, "cancelled", ()))

    def depth_changed(self) -> None:
        """Drop the wait and the drafts remembered, unless the planner's depth is still
        ``auto``."""
        if self._parts.depth() != "auto":
            self.drop()

    def drop(self) -> None:
        """Drop the wait and the drafts remembered, as the session is left."""
        self._forget()
        self._carried = ()

    async def close(self) -> None:
        """Drop the wait, and wait for it to stop, starting none from then on."""
        self._waiting = False
        await self._wait.close()

    def _forget(self) -> bool:
        """Cancel the wait; returns whether there was one."""
        waiting, self._waiting = self._waiting, False
        self._wait.cancel()
        return waiting

    async def _wait_out(self, stop: RuntimeStop, error: str) -> None:
        """Say when the planner carries on the turn ``stop``, with ``error``, cut off, and have
        it carry on then, in place of any wait before."""
        await self._wait.stop()
        at = self._resume_time(stop, error)
        await self._parts.post(Notice(message=word_waiting(stop, at)))
        self._waiting = self._wait.start(self._carry_on_at(at, carry_on_note(stop)))

    def _resume_time(self, stop: RuntimeStop, error: str) -> datetime:
        """When the planner carries on the turn ``stop``, with ``error``, cut off, as the runs'
        rules say, noting an outage on the backoff the runs share."""
        pause = self._parts.pause
        outage = self._parts.outages.stopped(stop, error)
        if outage is None:
            return limit_resume_time(stop, self._parts.usage(), pause.now(), pause.waits)
        return outage_resume_time(stop, outage, pause.now())

    async def _carry_on_at(self, at: datetime, note: str) -> None:
        """Wait until ``at``, then have the planner hear ``note``, saying so; while the session
        is halted, the turn waits in the planner's line until the halt lifts."""
        pause = self._parts.pause
        try:
            await pause.sleep(max(timedelta(), at - pause.now()))
        finally:
            self._waiting = False
        await self._parts.post(Notice(message=CARRYING_ON_NOTE))
        self._parts.carry_on(note)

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
