import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from orbit.agent.application.appeals import Appeals
from orbit.agent.application.desk import AgentDesk, Agents
from orbit.agent.application.habitat_waits import HabitatWaits
from orbit.agent.application.lane_runner import Kickable
from orbit.agent.application.lanes import Background, SessionGate, TurnSlot
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.appeals import (
    APPEAL_DROPPED_NOTE,
    word_appeal_resuming,
    word_held_run,
)
from orbit.agent.domain.habitat_waits import (
    HABITAT_RESUMING_NOTE,
    WAIT_DROPPED_NOTE,
    HabitatPaused,
    RunPause,
    word_waiting_refusal,
)
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import disabled_note
from orbit.agent.domain.usage_limits import (
    RESUMING_NOTE,
    WAIT_CANCELLED_NOTE,
    Outage,
    Outages,
    Paused,
    RuntimeStop,
    choose_resume_time,
    outage_paused_note,
    outage_resuming_note,
    paused_note,
    tasks_resuming_note,
)
from orbit.protocol import (
    INVALID,
    NOT_CONFIGURED,
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_USAGE_LIMIT,
    BusyLane,
    Event,
    Notice,
    UsageChanged,
)
from orbit.tracing import Span, current_span, use_span

TASKS_RUNNING_MESSAGE = "Tasks are already running."


@dataclass(frozen=True)
class WorkParts:
    work: WorkLane
    lanes: Kickable
    tasks: Tasks
    desk: AgentDesk
    post: Callable[[Event], None]
    gate: SessionGate
    usage: Callable[[], UsageChanged | None]
    paused_changed: Callable[[], None]
    name: BusyLane
    outages: Outages
    waits: HabitatWaits
    note_run: Callable[[], None]
    appeals: Appeals


@dataclass(frozen=True)
class _Restart:
    cause: Span
    note: str
    stopped_work: bool = True


class WorkTurns:
    """Runs the work lane's turns from ``parts``, one at a time; once :meth:`close` is called,
    nothing starts. A halt's :meth:`stop_turn` keeps the wait to start again, and a wait ending
    while halted starts the run once :meth:`lifted` is called."""

    def __init__(self, parts: WorkParts) -> None:
        self._parts = parts
        self._board = parts.tasks.board
        self._user_cancelled = False
        self._closed = False
        self._turns = TurnSlot(parts.name, TASKS_RUNNING_MESSAGE, parts.post)
        self._limit_wait = Background(parts.name, _posting(parts.post))
        self._wait_pending = False
        self._lane_started_wait = False
        self._halted_restart: _Restart | None = None
        self._paused: Paused | None = None
        self._restart_after_turn: _Restart | None = None
        self._turns.freed = self._turn_ended
        self._outages = parts.outages

    @property
    def running(self) -> bool:
        return self._turns.running

    @property
    def paused(self) -> RunPause | None:
        if self._paused is not None:
            return self._paused
        needs = self._find_habitat_needs()
        return None if needs is None else HabitatPaused(needs)

    @property
    def runtime_paused(self) -> str | None:
        return None if self._paused is None else self._paused.runtime

    def _find_habitat_needs(self) -> tuple[str, ...] | None:
        return self._parts.waits.needs

    async def run_tasks(self) -> None:
        """Start a run for the user, lifting a hold. Raises :class:`Refused` while the session is
        halted, a run runs or waits for the habitat, or a task still to run is in a disabled
        role."""
        self.check_run_tasks()
        await self._start_asked()

    def check_run_tasks(self) -> None:
        disabled = self._parts.work.disabled_waiting
        if disabled is not None:
            raise Refused(NOT_CONFIGURED, disabled_note(disabled))
        needs = self._find_habitat_needs()
        if needs is not None:
            raise Refused(INVALID, word_waiting_refusal(needs))
        appeal = self._parts.appeals.find_waiting()
        if appeal is not None:
            raise Refused(INVALID, word_held_run(appeal))

    def hold(self) -> None:
        self._user_cancelled = True
        if self.forget_wait():
            self._parts.post(Notice(message=WAIT_CANCELLED_NOTE))
            self._kick_lanes()
        if self._turns.running and not self._parts.work.stopped_by_user():
            self._turns.cancel()

    async def wake(self) -> None:
        """Run the work a review queued, started by the current span, unless something runs, the
        user held the lane or the session is halted."""
        await self._start(current_span(), asked=False)

    async def resume_habitat(self) -> None:
        await self._lift_wait(HABITAT_RESUMING_NOTE)

    async def resume_appeal(self, appeal_id: str) -> None:
        await self._lift_wait(word_appeal_resuming(appeal_id))

    async def drop_task(self, task_id: str) -> None:
        await self._parts.work.forget_unchecked(task_id)
        if await self._parts.waits.cancel(task_id):
            await self._lift_wait(WAIT_DROPPED_NOTE)
        elif self._parts.appeals.find_pending(task_id) is not None:
            await self._lift_wait(APPEAL_DROPPED_NOTE)

    async def _lift_wait(self, note: str) -> None:
        self._parts.paused_changed()
        self._rerun(_Restart(current_span(), note))

    def _rerun(self, restart: _Restart) -> None:
        if self._parts.gate.halted():
            if not self._wait_pending:
                self._halted_restart = restart
            return
        if self.running:
            self._restart_after_turn = restart
            return
        work = self._startable(asked=False)
        if work is None:
            return
        self._parts.post(Notice(message=restart.note))
        self._turns.begin(self._run(work, restart.cause))

    def _turn_ended(self) -> None:
        restart, self._restart_after_turn = self._restart_after_turn, None
        if restart is not None:
            self._rerun(restart)

    def forget_wait(self) -> bool:
        """Cancel the wait to start again, or the start once a halt lifts; returns whether there was
        one."""
        waiting, self._wait_pending = self._wait_pending, False
        due, self._halted_restart = self._halted_restart is not None, None
        self._limit_wait.cancel()
        self._pause_as(None)
        return due or waiting

    def pause_for(self, stop: RuntimeStop, error: str) -> bool:
        """Pause ``stop``'s runtime for a lane that starts by itself, then run the lanes' tasks
        waiting; returns whether that runtime is paused now. A pause already in force stays, so
        another runtime isn't paused, and nothing is once closed."""
        if self._paused is not None or self._closed:
            self._outages.passed_over(stop)
            return self._paused is not None and self._paused.runtime == stop.runtime
        paused, note, resuming = self._lane_pause(stop, error)
        self._wait_until(paused, note, _Restart(current_span(), resuming, stopped_work=False), None)
        return True

    def heard_from(self, runtime: str) -> None:
        self._outages.heard_from(runtime)

    def _lane_pause(self, stop: RuntimeStop, error: str) -> tuple[Paused, str, str]:
        outage = self._outages.stopped(stop, error)
        resuming = tasks_resuming_note(stop.name)
        return (*self._decide_pause(stop, outage), resuming)

    async def stop_turn(self) -> None:
        """Cancel the run, if any, as the session halts, and wait for it to end, keeping its wait to
        start again."""
        await self._turns.close()

    async def lifted(self) -> None:
        restart, self._halted_restart = self._halted_restart, None
        if restart is not None:
            await self._start_now(restart)

    async def close(self) -> None:
        """Cancel the run, if any, or its wait to start again, wait for it to end, and start nothing
        from then on."""
        self._closed = True
        self.forget_wait()
        try:
            await self._limit_wait.close()
        finally:
            await self._turns.close()

    @property
    def _waits(self) -> bool:
        waiting = self._wait_pending and not self._lane_started_wait
        return (
            self._user_cancelled
            or self.running
            or waiting
            or self._is_held()
            or self._parts.gate.halted()
        )

    def _is_held(self) -> bool:
        habitat = self._find_habitat_needs() is not None
        return habitat or self._parts.appeals.find_waiting() is not None

    async def _start_asked(self) -> None:
        self.forget_wait()
        self._kick_lanes()
        await self._start(current_span(), asked=True)

    def _kick_lanes(self) -> None:
        self._parts.lanes.kick()

    async def _start(self, cause: Span, *, asked: bool) -> None:
        work = self._startable(asked=asked)
        if work is not None:
            await self._turns.start(self._run(work, cause))

    def _startable(self, *, asked: bool) -> WorkLane | None:
        work = self._parts.work
        if self._closed:
            return None
        if asked:
            self._parts.gate.check()
            self._user_cancelled = False
        elif self._waits:
            return None
        next_work = work.next_work()
        if next_work is None or self._on_paused_runtime(next_work):
            return None
        return work

    def _on_paused_runtime(self, task_id: str) -> bool:
        if self._paused is None:
            return False
        role = self._board.get(task_id).task.role
        return self._agents.runtime(role) == self._paused.runtime

    async def _run(self, work: WorkLane, cause: Span) -> None:
        self._parts.note_run()
        with use_span(cause):
            end = await work.run(self._on_paused_runtime)
        if end not in ("limited", "api_unavailable"):
            return
        stop = work.runtime_stop
        assert stop is not None
        outage = self._outages.of(stop.runtime)
        await self._limit_wait.stop()
        if end == "limited":
            self._wait_for_reset(stop, cause)
        else:
            assert outage is not None
            self._wait_out(stop, outage, cause)

    def _decide_pause(self, stop: RuntimeStop, outage: Outage | None) -> tuple[Paused, str]:
        pause = self._pause
        at = choose_resume_time(stop, outage, self._parts.usage(), pause.now(), pause.waits)
        if outage is None:
            return Paused(at, PAUSED_FOR_USAGE_LIMIT, stop.runtime), paused_note(at, stop.name)
        note = outage_paused_note(at, outage.error, stop.name)
        return Paused(at, PAUSED_FOR_API_UNAVAILABLE, stop.runtime), note

    def _wait_for_reset(self, stop: RuntimeStop, cause: Span) -> None:
        paused, note = self._decide_pause(stop, None)
        self._pause_until(paused, note, _Restart(cause, RESUMING_NOTE))

    def _wait_out(self, stop: RuntimeStop, outage: Outage, cause: Span) -> None:
        paused, note = self._decide_pause(stop, outage)
        self._pause_until(paused, note, _Restart(cause, outage_resuming_note(stop.name)))

    def _pause_until(self, paused: Paused, note: str, restart: _Restart) -> None:
        stopped = self._turns.turn
        assert stopped is not None
        self._wait_until(paused, note, restart, stopped)

    def _wait_until(
        self, paused: Paused, note: str, restart: _Restart, stopped: asyncio.Task[object] | None
    ) -> None:
        self._parts.post(Notice(message=note))
        self._wait_pending, self._lane_started_wait = True, not restart.stopped_work
        self._pause_as(paused)
        self._limit_wait.start(self._start_again(stopped, paused.until, restart))

    def _pause_as(self, paused: Paused | None) -> None:
        changed = paused != self._paused
        self._paused = paused
        if changed:
            self._parts.paused_changed()

    async def _start_again(
        self, stopped: asyncio.Task[object] | None, at: datetime, restart: _Restart
    ) -> None:
        try:
            if stopped is not None:
                await asyncio.wait([stopped])
            pause = self._pause
            await pause.sleep(max(timedelta(), at - pause.now()))
        except Exception:
            self._wait_pending = False
            self._pause_as(None)
            raise
        self._wait_pending = False
        if self._parts.gate.halted():
            self._halted_restart = restart
            return
        await self._start_now(restart)

    async def _start_now(self, restart: _Restart) -> None:
        self._pause_as(None)
        self._kick_lanes()
        if not restart.stopped_work:
            self._parts.post(Notice(message=restart.note))
            await self._start(restart.cause, asked=False)
            return
        work = self._startable(asked=False)
        if work is None:
            return
        self._parts.post(Notice(message=restart.note))
        await self._turns.start(self._run(work, restart.cause))

    @property
    def _pause(self) -> LimitPause:
        return self._agents.pause

    @property
    def _agents(self) -> Agents:
        return self._parts.desk.agents


def _posting(post: Callable[[Event], None]) -> Callable[[Event], Awaitable[None]]:

    async def publish(event: Event) -> None:
        post(event)

    return publish
