"""The planner's auto depth carried out: as a planner turn ends, orbit accepts the drafts it
proposed and starts the work lane, through the work commands, so their gates apply; a turn a
usage limit or an outage cut off waits, as runs do, then carries on. As the session goes idle
with the tasks it accepted ended, orbit wakes the planner for the next phase, says the goal is
done, or stops a runaway run."""

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, assert_never

from orbit.agent.application.lanes import Background
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.autopilot import (
    CARRY_ON_CANCELLED_NOTE,
    CARRY_ON_DROPPED_NOTE,
    CARRYING_ON_NOTE,
    AcceptDrafts,
    AutoDecision,
    AutoStart,
    AutoState,
    CarriedTurns,
    CarryOn,
    EndedTurn,
    EndGoal,
    Goal,
    IdleDecision,
    LeaveDrafts,
    StartRefused,
    StopAuto,
    Wake,
    arm_goal,
    cancel_carried,
    carry_on_note,
    decide_drafts,
    decide_idle,
    decide_start,
    decide_started,
    disarm_goal,
    drop_carried,
    end_turn,
    find_answering_runtime,
    hear_message,
    hold_goal,
    mark_done,
    run_goal,
    settle_carried,
    stop_goal,
    wait_carried,
    word_accepted,
    word_done,
    word_stopped,
    word_waiting,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitat_waits import RunPause
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.usage_limits import (
    Outages,
    RuntimeStop,
    choose_resume_time,
)
from orbit.protocol import (
    AUTO_DONE,
    PLANNER,
    AcceptTask,
    AutoEnded,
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
    def paused(self) -> RunPause | None: ...


def _word_stop(stop: StopAuto) -> tuple[Notice, AutoEnded]:
    """The notice and the event saying auto stopped as ``stop`` says."""
    notice = Notice(message=word_stopped(stop.outcome, stop.phases))
    return notice, AutoEnded(outcome=stop.outcome, phases=stop.phases, summary="")


@dataclass(frozen=True)
class AutopilotParts:
    """What the auto depth works with: the session's ``board``, ``handle``, which handles the
    work commands, the work lane's state in ``lane``, ``depth``, the planner's depth in effect,
    ``check``, which refuses work by raising :class:`Refused` while the session is halted,
    ``post``, which publishes an event, ``carry_on``, which has the planner hear a note in a
    turn of its own, ``drop_carry_ons``, which drops those turns still waiting in the planner's
    line, returning whether there were any, ``carrying_on``, whether a turn carrying on waits
    in the planner's line or runs, ``pause``, which times its waits, ``usage``, the
    usage limits fetched last, if any, each runtime's ``outages``, the runs' backoff its
    waits share, ``announce``, which publishes an event without blocking, and ``save``, which
    saves the session."""

    board: TaskBoard
    handle: HandleCommand
    lane: WorkLaneState
    depth: Callable[[], PlannerDepth]
    check: Callable[[], None]
    post: Callable[[Event], Awaitable[None]]
    carry_on: Callable[[str], None]
    drop_carry_ons: Callable[[], bool]
    carrying_on: Callable[[], bool]
    pause: LimitPause
    usage: Callable[[], UsageChanged | None]
    outages: Outages
    announce: Callable[[Event], None]
    save: Callable[[], Awaitable[None]]


class Autopilot:
    """Carries out the auto depth for one session, from ``parts``: as a planner turn completes
    at ``auto``, it accepts the drafts that turn proposed that are still drafts and starts the
    work lane as ``RunTasks`` does, or leaves them joining the run going, or waiting for the
    lane's pause to end; a turn that didn't complete leaves its drafts, saying why. A refusal is
    said as a notice, and the drafts not accepted stay drafts.

    A turn a usage limit cut off waits until the reset, and one an outage cut off waits on the
    runs' backoff, then the planner carries on in a turn of its own; the cut-off turns' drafts
    are remembered, with the summary one marked the goal done with, until a turn completes,
    which accepts them with its own, or fails otherwise, which leaves them. One wait at a time:
    a turn cut off again replaces it, and a planner turn that ends otherwise ends it, and drops
    a turn carrying on that a busy lane or a halt keeps waiting in the planner's line, saying
    so, as it was said to be carrying on; a message to the planner cancels it, as do
    :meth:`hold` and :meth:`stop`, saying so, all keeping the drafts and the summary remembered, and
    :meth:`note_cancelled`, which ends it as a cancelled turn; :meth:`drop`, a reset of the
    planner's conversation, a depth changed away from ``auto`` and :meth:`close` drop it, with
    the drafts and the summary remembered.

    The tasks accepted arm a wake-up: once :meth:`note_idle` finds them ended, the planner
    hears what landed and what failed in a turn of its own, the next phase; a turn
    calling ``finish_goal`` marks the goal done, so the session going idle says so instead of
    waking it. Auto stops instead, saying why, after a phase that landed nothing, after
    :data:`PHASE_CAP` phases in a row with no message to the planner, and after a wake-up turn
    that completed planning nothing without marking the goal done; the next turn to have drafts
    accepted arms the wake-up again. :meth:`hold` disarms the wake-up, :meth:`stop` disarms it
    and arms none until the planner hears a message, a message to the planner after the goal
    was marked done starts a new goal, and :meth:`drop`, a reset of the planner's conversation
    and a depth changed away from ``auto`` forget the goal.

    Its :attr:`state` is saved with the session, after each auto turn, each idle decision,
    :meth:`hold` and :meth:`stop` too, and :meth:`restore`d
    as the session reopens, starting nothing: the wake-up is held until the session runs again,
    as :meth:`note_run` says or a turn's drafts are accepted, and :meth:`close` holds it too, so
    the session saved as orbit closes keeps the goal."""

    def __init__(self, parts: AutopilotParts) -> None:
        self._parts = parts
        self._wait = Background(PLANNER, parts.post)  # Waits to carry on a cut-off turn.
        self._carried = CarriedTurns()  # The cut-off turns carried on, and if their wait runs.
        self._goal = Goal()  # The phases so far, the tasks armed, if done, the turn awaited.
        self._saving = Background(PLANNER, parts.post)  # Saves the goal an idle decision changed.

    async def turn_ended(self, turn: EndedTurn) -> None:
        """Act on ``turn``, which just ended, as the auto depth says; another role's turn
        leaves the planner's drafts and wait as they are."""
        if turn.role != PLANNER:
            return
        self._hear_from(turn)
        depth = self._parts.depth()
        drafts = {state.id for state in self._parts.board.drafts_of(PLANNER)}
        decision = decide_drafts(turn, depth, drafts, self._carried.drafts)
        if depth == "auto":
            self._goal = mark_done(self._goal, turn, decision, self._carried)
        await self._settle(turn, decision)
        await self._carry_out(decision, turn.error)
        if depth == "auto":
            await self._end_turn(turn, decision)
            await self._parts.save()

    async def _end_turn(self, turn: EndedTurn, decision: AutoDecision) -> None:
        """Note on the goal that ``turn`` ended, ``decision`` saying what became of its drafts,
        stopping auto if it was a wake-up turn that planned nothing."""
        ended = end_turn(self._goal, turn, decision)
        if not isinstance(ended, StopAuto):
            self._goal = ended
            return
        self._goal = ended.goal
        for event in _word_stop(ended):
            await self._parts.post(event)

    async def _settle(self, turn: EndedTurn, decision: AutoDecision) -> None:
        """Remember the drafts and the summary of ``turn``, cut off and carrying on, as
        ``decision`` says, or take over from the wait and forget them."""
        if not isinstance(decision, CarryOn):
            await self._take_over()
        self._carried = settle_carried(self._carried, turn, decision)

    async def _take_over(self) -> None:
        """End the wait and drop the turn carrying on waiting in the planner's line, as the turn
        that ended took over their job, saying so of the turn dropped, which was said to be
        carrying on."""
        self._forget()
        if self._parts.drop_carry_ons():
            await self._parts.post(Notice(message=CARRY_ON_DROPPED_NOTE))

    def _hear_from(self, turn: EndedTurn) -> None:
        """Forget the outage of the runtime that answered ``turn``, if one did, on the backoff
        the runs share, as a run that ends without one does."""
        runtime = find_answering_runtime(turn)
        if runtime is not None:
            self._parts.outages.heard_from(runtime)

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
        instead; the drafts and the summary remembered are still taken up once a turn completes.
        The message starts the count of phases in a row afresh, and after the goal was marked
        done it starts a new goal, its phases counted from 1 again."""
        if role == PLANNER:
            self._forget()
            self._goal = hear_message(self._goal)

    def reset(self, role: str) -> None:
        """Drop the wait and the drafts and summary remembered, if ``role`` is the planner, whose
        conversation was reset, so nothing carries on the discarded conversation's turn."""
        if role == PLANNER:
            self.drop()

    async def hold(self) -> None:
        """Cancel the wait and disarm the wake-up, as the user stops the work, saying so if
        there was a wait, and save the session with the wake-up disarmed."""
        await self._hold(disarm_goal(self._goal))

    async def stop(self) -> None:
        """Cancel the wait and disarm the wake-up, as :meth:`hold` does, as the batch the
        session runs in stops, and arm none for the tasks accepted from then on, such as those of
        a planner turn running, until the planner hears a message, such as the batch's resume."""
        await self._hold(stop_goal(self._goal))

    async def _hold(self, goal: Goal) -> None:
        """Cancel the wait, the goal going on as ``goal``, saying so if there was a wait, and
        save the session."""
        self._goal = goal
        if self._forget():
            await self._parts.post(Notice(message=CARRY_ON_CANCELLED_NOTE))
        await self._parts.save()

    async def note_cancelled(self, roles: Collection[str]) -> None:
        """End the wait as a cancelled turn, accepting nothing, if the user cancelled the turns
        of ``roles`` and the planner is among them."""
        if PLANNER in roles and self._forget():
            await self.turn_ended(EndedTurn(PLANNER, "cancelled", ()))

    def depth_changed(self) -> None:
        """Drop the wait, the drafts remembered and the goal, unless the planner's depth is
        still ``auto``."""
        if self._parts.depth() != "auto":
            self.drop()

    def drop(self) -> None:
        """Drop the wait, the drafts and summary remembered and the goal, as the session is
        left."""
        self._wait.cancel()
        self._carried = drop_carried(self._carried)
        self._goal = Goal()

    async def close(self) -> None:
        """Cancel the wait and hold the wake-up, keeping the drafts and summary remembered and
        the goal for the session to save, and wait for the wait and a save under way to stop,
        starting neither from then on: the session's final save holds the goal."""
        self._carried = cancel_carried(self._carried)
        self._goal = hold_goal(self._goal)
        await self._wait.close()
        await self._saving.close()

    @property
    def state(self) -> AutoState:
        """The goal and the cut-off turns carried, to save with the session."""
        return AutoState(self._goal, self._carried)

    def restore(self, state: AutoState) -> None:
        """Take on ``state``, as the session saved with it opens, starting nothing."""
        self._goal, self._carried = state.goal, state.carried

    def note_run(self) -> None:
        """Release the wake-up held as the session reopened, as the session runs again."""
        self._goal = run_goal(self._goal)

    def note_idle(self) -> None:
        """Act on the session being idle, nothing running nor waiting on a merge hold: once the
        tasks the wake-up waits for have ended, say the goal is done if the planner marked it so,
        stop auto if the phase landed nothing or reached the phase cap, or wake the planner for
        the next phase; nothing at any depth but ``auto``, nor while a cut-off turn waits to
        carry on, its wait not ended or the turn carrying it on waiting in the planner's line or
        running. The session is saved after, in the background, with the goal changed."""
        carrying_on = self._parts.carrying_on()
        decision = decide_idle(self._goal, self._parts.board.tasks, self._carried, carrying_on)
        if decision is not None and self._parts.depth() == "auto":
            self._carry_out_idle(decision)
            self._saving.start(self._save())

    async def _save(self) -> None:
        """Save the session, with the goal as it is when the save runs."""
        await self._parts.save()

    def _carry_out_idle(self, decision: IdleDecision) -> None:
        """Do as ``decision`` says as the session goes idle."""
        match decision:
            case Wake(note=note, goal=goal):
                self._goal = goal
                self._parts.carry_on(note)
            case EndGoal(phases=phases, summary=summary):
                self._goal = Goal()
                self._parts.announce(Notice(message=word_done(phases, summary)))
                self._parts.announce(AutoEnded(outcome=AUTO_DONE, phases=phases, summary=summary))
            case StopAuto(goal=goal):
                self._goal = goal
                for event in _word_stop(decision):
                    self._parts.announce(event)
            case _:
                assert_never(decision)

    def _forget(self) -> bool:
        """Cancel the wait; returns whether it hadn't ended."""
        stage = self._carried.stage
        self._carried = cancel_carried(self._carried)
        self._wait.cancel()
        return stage == "waiting"

    async def _wait_out(self, stop: RuntimeStop, error: str) -> None:
        """Say when the planner carries on the turn ``stop``, with ``error``, cut off, and have
        it carry on then, in place of any wait before."""
        await self._wait.stop()
        at = self._resume_time(stop, error)
        await self._parts.post(Notice(message=word_waiting(stop, at)))
        started = self._wait.start(self._carry_on_at(at, carry_on_note(stop)))
        self._carried = (wait_carried if started else cancel_carried)(self._carried)

    def _resume_time(self, stop: RuntimeStop, error: str) -> datetime:
        """When the planner carries on the turn ``stop``, with ``error``, cut off, as the runs'
        rules say, noting an outage on the backoff the runs share."""
        pause = self._parts.pause
        outage = self._parts.outages.stopped(stop, error)
        return choose_resume_time(stop, outage, self._parts.usage(), pause.now(), pause.waits)

    async def _carry_on_at(self, at: datetime, note: str) -> None:
        """Wait until ``at``, then have the planner hear ``note``, saying so; while the session
        is halted, the turn waits in the planner's line until the halt lifts, unless the halt
        drops it, and the planner's seat says whether it's pending."""
        pause = self._parts.pause
        try:
            await pause.sleep(max(timedelta(), at - pause.now()))
        finally:
            self._carried = cancel_carried(self._carried)
        await self._parts.post(Notice(message=CARRYING_ON_NOTE))
        self._parts.carry_on(note)

    async def _accept(self, task_ids: tuple[str, ...]) -> None:
        """Accept the drafts ``task_ids`` that are still drafts and start the run, saying so,
        with the refusal that stopped the rest being accepted or the run starting; a refusal
        before any were accepted is said alone."""
        try:
            self._parts.check()
            accepted, refusal = await self._accept_each(task_ids)
        except Refused as refused:
            await self._parts.post(Notice(message=refused.message))
            return
        self._goal = arm_goal(self._goal, accepted)
        start = await self._start()
        await self._parts.post(Notice(message=word_accepted(len(accepted), start, refusal)))

    async def _accept_each(self, task_ids: tuple[str, ...]) -> tuple[list[str], str | None]:
        """Accept the drafts ``task_ids`` in order, skipping those no longer drafts; returns the
        ids of those accepted and the message of the refusal that stopped the rest, if one did.
        Raises :class:`Refused` if one is refused before any was accepted."""
        accepted: list[str] = []
        for task_id in task_ids:
            if not self._is_draft(task_id):
                continue
            try:
                await self._parts.handle(AcceptTask(task_id=task_id), AUTO_COMMAND_ID)
            except Refused as refusal:
                if not accepted:
                    raise
                return accepted, refusal.message
            accepted.append(task_id)
        return accepted, None

    def _is_draft(self, task_id: str) -> bool:
        """Whether ``task_id`` is still one of the planner's drafts."""
        return any(state.id == task_id for state in self._parts.board.drafts_of(PLANNER))

    async def _start(self) -> AutoStart | StartRefused:
        """Start the run as ``RunTasks`` does, unless it's going or paused; returns what became
        of it, or its refusal."""
        lane = self._parts.lane
        start = decide_start(lane.running, lane.paused is not None)
        if start is not None:
            return start
        try:
            disposition = await self._parts.handle(RunTasks(), AUTO_COMMAND_ID)
        except Refused as refusal:
            return StartRefused(refusal.message)
        return decide_started(disposition)
