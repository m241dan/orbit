from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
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
    FinishAnswer,
    Goal,
    IdleDecision,
    LeaveDrafts,
    ScenarioFacts,
    StartRefused,
    StopAuto,
    Wake,
    arm_goal,
    cancel_carried,
    carry_on_note,
    count_phases,
    decide_drafts,
    decide_finish_goal,
    decide_idle,
    decide_start,
    decide_started,
    disarm_goal,
    drop_carried,
    end_turn,
    find_answering_runtime,
    hear_message,
    hold_goal,
    is_opening_phase,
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
from orbit.agent.domain.scenario_runs import UnfinishedVerdict
from orbit.agent.domain.scenarios import StoredScenario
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

HandleCommand = Callable[[AcceptTask | RunTasks, str], Awaitable[Disposition]]
"""Handles a work command, given its id, as the work commands do: returns whether it ran or was
queued, and raises :class:`Refused` to refuse it."""


class WorkLaneState(Protocol):
    @property
    def running(self) -> bool: ...

    @property
    def paused(self) -> RunPause | None: ...


def _word_stop(stop: StopAuto) -> tuple[Notice, AutoEnded]:
    notice = Notice(message=word_stopped(stop.outcome, stop.phases, stop.stuck))
    return notice, AutoEnded(outcome=stop.outcome, phases=stop.phases, summary="")


@dataclass(frozen=True)
class AutopilotParts:
    """What :class:`Autopilot` works with; among them, the session's ``scenarios``, the fixes each
    may take, ``fix_cap``, the ids of those a run is going or due for, ``running``, which hold
    a goal marked done open until its approved ones pass, and how the last run of those it came
    out killed or unprepared for did, ``unfinished``, which stops the goal. ``phase_opening`` is
    told the drafts an accept that opens a phase is about to accept, and then none once it's
    done, and ``phase_queued`` the drafts it accepted."""

    board: TaskBoard
    handle: HandleCommand
    lane: WorkLaneState
    depth: Callable[[], PlannerDepth]
    check: Callable[[], None]
    post: Callable[[Event], Awaitable[None]]
    carry_on: Callable[[str], None]
    drop_carry_ons: Callable[[], bool]
    carrying_on: Callable[[], bool]
    awaiting_reply: Callable[[], bool]
    pause: LimitPause
    usage: Callable[[], UsageChanged | None]
    outages: Outages
    announce: Callable[[Event], None]
    save: Callable[[], Awaitable[None]]
    phase_queued: Callable[[Sequence[str]], Awaitable[None]]
    phase_opening: Callable[[Sequence[str]], None]
    scenarios: Callable[[], Sequence[StoredScenario]]
    fix_cap: Callable[[], int]
    running: Callable[[], frozenset[int]]
    unfinished: Callable[[], Mapping[int, UnfinishedVerdict]]


class Autopilot:
    """Carries out the auto depth for one session, one wait at a time; its :attr:`state` is
    saved with the session and :meth:`restore`d as it reopens, starting nothing."""

    def __init__(self, parts: AutopilotParts) -> None:
        self._parts = parts
        self._carry_on_wait = Background(PLANNER, parts.post)
        self._carried = CarriedTurns()
        self._goal = Goal()
        self._goal_saving = Background(PLANNER, parts.post)

    async def turn_ended(self, turn: EndedTurn) -> None:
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
        ended = end_turn(self._goal, turn, decision, self._parts.awaiting_reply())
        if not isinstance(ended, StopAuto):
            self._goal = ended
            return
        self._goal = ended.goal
        for event in _word_stop(ended):
            await self._parts.post(event)

    async def _settle(self, turn: EndedTurn, decision: AutoDecision) -> None:
        if not isinstance(decision, CarryOn):
            await self._take_over()
        self._carried = settle_carried(self._carried, turn, decision)

    async def _take_over(self) -> None:
        self._forget()
        if self._parts.drop_carry_ons():
            await self._parts.post(Notice(message=CARRY_ON_DROPPED_NOTE))

    def _hear_from(self, turn: EndedTurn) -> None:
        runtime = find_answering_runtime(turn)
        if runtime is not None:
            self._parts.outages.heard_from(runtime)

    async def _carry_out(self, decision: AutoDecision, error: str) -> None:
        match decision:
            case AcceptDrafts(task_ids=task_ids):
                await self._accept(task_ids)
            case CarryOn(stop=stop):
                await self._wait_out(stop, error)
            case LeaveDrafts(notice=str(notice)):
                await self._parts.post(Notice(message=notice))

    def hear_message(self, role: str) -> None:
        if role == PLANNER:
            self._forget()
            self._goal = hear_message(self._goal)

    def reset(self, role: str) -> None:
        if role == PLANNER:
            self.drop()

    async def hold(self) -> None:
        await self._hold(disarm_goal(self._goal))

    async def stop(self) -> None:
        await self._hold(stop_goal(self._goal))

    async def _hold(self, goal: Goal) -> None:
        self._goal = goal
        if self._forget():
            await self._parts.post(Notice(message=CARRY_ON_CANCELLED_NOTE))
        await self._parts.save()

    async def note_cancelled(self, roles: Collection[str]) -> None:
        if PLANNER in roles and self._forget():
            await self.turn_ended(EndedTurn(PLANNER, "cancelled", ()))

    def depth_changed(self) -> None:
        if self._parts.depth() != "auto":
            self.drop()

    def drop(self) -> None:
        self._carry_on_wait.cancel()
        self._carried = drop_carried(self._carried)
        self._goal = Goal()

    async def close(self) -> None:
        """Cancel the wait and hold the wake-up, and wait for the wait and a save under way to
        stop, starting neither from then on, so the session's final save holds the goal."""
        self._carried = cancel_carried(self._carried)
        self._goal = hold_goal(self._goal)
        await self._carry_on_wait.close()
        await self._goal_saving.close()

    @property
    def phase(self) -> int:
        return count_phases(self._goal)

    @property
    def state(self) -> AutoState:
        return AutoState(self._goal, self._carried)

    def restore(self, state: AutoState) -> None:
        """Take on ``state``, as the session saved with it opens, starting nothing."""
        self._goal, self._carried = state.goal, state.carried

    def note_run(self) -> None:
        self._goal = run_goal(self._goal)

    def answer_finish_goal(self) -> FinishAnswer:
        parts = self._parts
        return decide_finish_goal(self._goal.delivered, parts.scenarios(), parts.board.tasks)

    def note_scenarios(self) -> None:
        """Decide afresh, as :meth:`note_idle` does, while the goal is marked done, so that the
        goal its approved scenarios hold open ends or stops as soon as it can."""
        if self._goal.summary is not None:
            self.note_idle()

    def note_idle(self) -> None:
        parts = self._parts
        held = ScenarioFacts(
            tuple(parts.scenarios()), parts.fix_cap(), parts.running(), parts.unfinished()
        )
        decision = decide_idle(
            self._goal, parts.board.tasks, self._carried, parts.carrying_on(), held
        )
        if decision is not None and parts.depth() == "auto":
            self._carry_out_idle(decision)
            self._goal_saving.start(self._save())

    async def _save(self) -> None:
        await self._parts.save()

    def _carry_out_idle(self, decision: IdleDecision) -> None:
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
        stage = self._carried.stage
        self._carried = cancel_carried(self._carried)
        self._carry_on_wait.cancel()
        return stage == "waiting"

    async def _wait_out(self, stop: RuntimeStop, error: str) -> None:
        await self._carry_on_wait.stop()
        at = self._resume_time(stop, error)
        await self._parts.post(Notice(message=word_waiting(stop, at)))
        started = self._carry_on_wait.start(self._carry_on_at(at, carry_on_note(stop)))
        self._carried = (wait_carried if started else cancel_carried)(self._carried)

    def _resume_time(self, stop: RuntimeStop, error: str) -> datetime:
        pause = self._parts.pause
        outage = self._parts.outages.stopped(stop, error)
        return choose_resume_time(stop, outage, self._parts.usage(), pause.now(), pause.waits)

    async def _carry_on_at(self, at: datetime, note: str) -> None:
        pause = self._parts.pause
        try:
            await pause.sleep(max(timedelta(), at - pause.now()))
        finally:
            self._carried = cancel_carried(self._carried)
        await self._parts.post(Notice(message=CARRYING_ON_NOTE))
        self._parts.carry_on(note)

    async def _accept(self, task_ids: tuple[str, ...]) -> None:
        if is_opening_phase(self._goal, arm_goal(self._goal, task_ids)):
            self._parts.phase_opening(task_ids)
        try:
            await self._accept_drafts(task_ids)
        finally:
            self._parts.phase_opening(())

    async def _accept_drafts(self, task_ids: tuple[str, ...]) -> None:
        try:
            self._parts.check()
            accepted, refusal = await self._accept_each(task_ids)
        except Refused as refused:
            await self._parts.post(Notice(message=refused.message))
            return
        before = self._goal
        self._goal = arm_goal(before, accepted)
        if is_opening_phase(before, self._goal):
            await self._parts.phase_queued(accepted)
        start = await self._start()
        await self._parts.post(Notice(message=word_accepted(len(accepted), start, refusal)))

    async def _accept_each(self, task_ids: tuple[str, ...]) -> tuple[list[str], str | None]:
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
        return any(state.id == task_id for state in self._parts.board.drafts_of(PLANNER))

    async def _start(self) -> AutoStart | StartRefused:
        lane = self._parts.lane
        match decide_start(lane.running, lane.paused is not None):
            case "joined" | "paused" as kept:
                return kept
            case "to_start":
                pass
            case unexpected:
                assert_never(unexpected)
        try:
            disposition = await self._parts.handle(RunTasks(), AUTO_COMMAND_ID)
        except Refused as refusal:
            return StartRefused(refusal.message)
        return decide_started(disposition)
