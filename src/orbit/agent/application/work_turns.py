"""When the work lane runs: on the user's asking, after a review queues work unless the user
held it or the session halted, and again by itself once the usage limit of the runtime that
stopped it resets, or, if that runtime's API not answering stopped it, after a backoff that grows
with each outage in a row, saying meanwhile until when, why and on which runtime it's paused. The
lane keeps its order, so it waits; the lanes that start by themselves start no task on that
runtime meanwhile, and run those with it. A run remembers what started it, which its tasks'
spans link to.

A task in a lane that starts by itself whose agent hits its runtime's usage limit or finds its API
not answering pauses that runtime too, timed by the same rules: each runtime has one backoff, which
outages in every lane count on in a row, and which an agent on it ending its run in any lane
without one, or hitting its usage limit, starts over. While one pause is in force, it stays, and
the work lane's own stop takes its place.
Meanwhile the work lane runs its tasks in order up to the first on the paused runtime, then waits
for the pause to end.

A run that ends at a task asking for what the habitat lacks waits for the habitat instead, with
no time to start again: the user's run is refused meanwhile, and the run starts again by itself
once the habitat is proven anew, or the task waiting is removed: once the halt lifts if the session
is halted then, or once the turn running then ends."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from orbit.agent.application.desk import AgentDesk, Agents
from orbit.agent.application.habitat_waits import HabitatWaits
from orbit.agent.application.lane_runner import Kickable
from orbit.agent.application.lanes import Background, SessionGate, TurnSlot
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.work_lane import WorkLane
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
from orbit.execution import ignore_change
from orbit.protocol import (
    INVALID,
    NOT_CONFIGURED,
    PAUSED_FOR_API_UNAVAILABLE,
    PAUSED_FOR_USAGE_LIMIT,
    WORK_LANE,
    BusyLane,
    Event,
    Notice,
    UsageChanged,
)
from orbit.tracing import Span, current_span, use_span

NO_AGENTS_MESSAGE = "Tasks need agents, and none are set up."
TASKS_RUNNING_MESSAGE = "Tasks are already running."


@dataclass(frozen=True)
class WorkParts:
    """What decides when the work lane runs: the ``work`` lane and the ``lanes`` that start by
    themselves, if any, the ``tasks`` they run, the agents' ``desk``, if any,
    ``post``, which publishes events without blocking, the session's ``gate``, which tells
    whether it's halted, ``usage``, the usage limits fetched last, if any, ``paused_changed``,
    called whenever :attr:`WorkTurns.paused` changes, the work lane's ``name``, the lane whose
    roles merge, each runtime's ``outages``, the ones the ``work`` lane notes its runs' stops and
    its agents' runs in, which time every lane's pauses for an outage, and the ``waits`` for the
    habitat, if habitats are enabled, which pause the work lane while a task waits there."""

    work: WorkLane | None
    lanes: Kickable | None
    tasks: Tasks
    desk: AgentDesk | None
    post: Callable[[Event], None]
    gate: SessionGate
    usage: Callable[[], UsageChanged | None] = lambda: None
    paused_changed: Callable[[], None] = ignore_change
    name: BusyLane = WORK_LANE
    outages: Outages = field(default_factory=Outages)
    waits: HabitatWaits | None = None


@dataclass(frozen=True)
class _Restart:
    """A stopped run starting again by itself: the span that started it, ``cause``, and the
    ``note`` said as it starts again; with ``work`` false, a pause a lane that starts by itself
    started, which ends by running the lanes' tasks waiting alone."""

    cause: Span
    note: str
    work: bool = True


class WorkTurns:
    """Runs the work lane's turns from ``parts``, one at a time.

    The user's :meth:`run_tasks` starts a run, refused while one runs; :meth:`hold` cancels it
    and keeps :meth:`wake`, a review's request, from starting another until the user asks again.
    While the session is halted, :meth:`wake` starts nothing either. A run a runtime's usage
    limit stopped starts again by itself once the limit resets, and one a runtime's API not
    answering stopped after a backoff, longer for each outage on that runtime in a row in any
    lane, unless the user runs the work or holds it first, or
    :meth:`forget_wait` is called as the session is left; a halt's :meth:`stop_turn` keeps the
    wait, and one ending while halted starts the run once :meth:`lifted` is called. Until the
    run starts again or its wait is cancelled or dropped, :attr:`paused` says when it starts
    again, why and on which runtime. The lanes that start by themselves are kicked as the run
    starts again by itself or the user cancels its wait, and with every run the user asks for.
    During a pause a lane that starts by itself started, a run stops before a task on the paused
    runtime, which runs once the pause ends. Once :meth:`close` is called, nothing starts.

    A run is started by the span current as it's asked for: the command's asking for it, or the
    review's whose suggestions it runs. The run keeps that span when it starts again by itself,
    and its tasks' spans link to it.
    """

    def __init__(self, parts: WorkParts) -> None:
        self._parts = parts
        self._board = parts.tasks.board
        self._held = False  # The user cancelled: don't start work by itself.
        self._closed = False  # The host is going away: start nothing.
        self._turns = TurnSlot(parts.name, TASKS_RUNNING_MESSAGE, parts.post)
        # A run the usage limit or an outage stopped waits here to start again.
        self._wait = Background(parts.name, _posting(parts.post))
        self._waiting = False  # The wait hasn't ended yet.
        self._lane_wait = False  # A lane that starts by itself started the wait.
        # How the run whose wait ended while the session was halted starts again, if one did.
        self._due: _Restart | None = None
        self._paused: Paused | None = None  # Until the waiting run starts again, and why.
        # How the run the habitat let go while a turn ran starts once it ends, if it did.
        self._after_turn: _Restart | None = None
        self._turns.freed = self._turn_ended
        self._outages = parts.outages

    @property
    def running(self) -> bool:
        return self._turns.running

    @property
    def paused(self) -> RunPause | None:
        """When the run the usage limit or an outage stopped starts again, why and on which
        runtime, until it does or its wait is cancelled or dropped; or else what the habitat is
        to gain while the run waits for it; none while no run waits to."""
        if self._paused is not None:
            return self._paused
        needs = self._find_habitat_needs()
        return None if needs is None else HabitatPaused(needs)

    @property
    def runtime_paused(self) -> str | None:
        """The runtime a usage limit or an outage paused, on which no lane that starts by
        itself starts a task; none while none is."""
        return None if self._paused is None else self._paused.runtime

    def _find_habitat_needs(self) -> tuple[str, ...] | None:
        """What the work lane waits for the habitat to gain; none while it doesn't wait."""
        waits = self._parts.waits
        return None if waits is None else waits.needs

    async def run_tasks(self) -> None:
        """Start a run for the user, lifting a hold; refused without agents, with a task still to
        run whose role is disabled, or while one runs."""
        self.check_run_tasks()
        await self._start_asked()

    def check_run_tasks(self) -> None:
        """Refuse :meth:`run_tasks` if it couldn't start a run at all, without agents, if a
        task still to run is in a disabled role, which no run runs, naming that role, or while
        the run waits for the habitat, naming what it waits for."""
        work = self._parts.work
        if work is None:
            raise Refused(NOT_CONFIGURED, NO_AGENTS_MESSAGE)
        disabled = work.disabled_waiting
        if disabled is not None:
            raise Refused(NOT_CONFIGURED, disabled_note(disabled))
        needs = self._find_habitat_needs()
        if needs is not None:
            raise Refused(INVALID, word_waiting_refusal(needs))

    def hold(self) -> None:
        """Cancel the run, or its wait to start again, which lets the other lanes start their
        tasks again, and hold the lane until the user asks for work again."""
        self._held = True
        if self.forget_wait():
            self._parts.post(Notice(message=WAIT_CANCELLED_NOTE))
            self._kick_lanes()
        if self._turns.running:
            assert self._parts.work is not None  # Only the work lane takes work turns.
            if not self._parts.work.stopped_by_user():
                self._turns.cancel()  # The turn hasn't begun its run, so nothing is left to end.

    async def wake(self) -> None:
        """Run the work a review queued, started by the review's span, the current one, unless
        something runs, the user cancelled or the session is halted."""
        await self._start(current_span(), asked=False)

    async def resume_habitat(self) -> None:
        """Start the run the habitat paused again, now the habitat is proven anew, unless
        something keeps it waiting."""
        await self._lift_habitat(HABITAT_RESUMING_NOTE)

    async def drop_task(self, task_id: str) -> None:
        """Drop the wait of task ``task_id``, removed, for the habitat, if it waited, and start
        the run it paused again, unless something keeps it waiting."""
        waits = self._parts.waits
        if waits is not None and await waits.cancel(task_id):
            await self._lift_habitat(WAIT_DROPPED_NOTE)

    async def _lift_habitat(self, note: str) -> None:
        """Tell that the run's wait for the habitat lifted, and start the run again, saying
        ``note``, started by the span current, unless something keeps it waiting or no work is
        left."""
        self._parts.paused_changed()
        self._rerun(_Restart(current_span(), note))

    def _rerun(self, restart: _Restart) -> None:
        """Start the run the habitat's wait lifting lets go again, as ``restart`` says: once the
        halt lifts while the session is halted, once the turn running ends while one runs, and
        now otherwise, unless something keeps it waiting or no work is left."""
        if self._parts.gate.halted():
            if not self._waiting:  # A wait running starts the work as it ends.
                self._due = restart
            return
        if self.running:
            self._after_turn = restart
            return
        work = self._startable(asked=False)
        if work is None:
            return
        self._parts.post(Notice(message=restart.note))
        self._turns.begin(self._run(work, restart.cause))

    def _turn_ended(self) -> None:
        """Start the run the habitat's wait let go while the turn ran, if it did, now it has
        ended."""
        restart, self._after_turn = self._after_turn, None
        if restart is not None:
            self._rerun(restart)

    def forget_wait(self) -> bool:
        """Cancel the wait to start again of a run the usage limit or an outage stopped, or its
        start once a halt lifts; returns whether there was one."""
        waiting, self._waiting = self._waiting, False
        due, self._due = self._due is not None, None
        self._wait.cancel()
        self._pause_as(None)
        return due or waiting

    def pause_for(self, stop: RuntimeStop, error: str) -> bool:
        """Pause ``stop``'s runtime, whose agent in a lane that starts by itself hit its usage
        limit or, with ``error``, found its API not answering, timed as the work lane's pauses
        are, then run the lanes' tasks waiting; returns whether that runtime is paused now. A
        pause already in force stays, so another runtime isn't paused, and nothing is once
        closed; a usage limit still starts its runtime's backoff over then, while an outage,
        which starts no wait, doesn't count."""
        if self._paused is not None or self._closed:
            self._outages.passed_over(stop)
            return self._paused is not None and self._paused.runtime == stop.runtime
        paused, note, resuming = self._lane_pause(stop, error)
        self._wait_until(paused, note, _Restart(current_span(), resuming, work=False), None)
        return True

    def heard_from(self, runtime: str) -> None:
        """Forget ``runtime``'s outage, in every lane, now an agent on it in a lane that starts
        by itself ended its run without it."""
        self._outages.heard_from(runtime)

    def _lane_pause(self, stop: RuntimeStop, error: str) -> tuple[Paused, str, str]:
        """How long ``stop`` pauses its runtime, what's said of it, and what's said as it ends,
        noting it among the outages: an outage, with ``error``, counts among those in a row of
        its runtime, and a usage limit starts its backoff over."""
        outage = self._outages.stopped(stop, error)
        resuming = tasks_resuming_note(stop.name)
        return (*self._decide_pause(stop, outage), resuming)

    async def stop_turn(self) -> None:
        """Cancel the run, if any, as the session halts, and wait for it to end, keeping its
        wait to start again."""
        await self._turns.close()

    async def lifted(self) -> None:
        """Start the run again whose wait ended while the session was halted, now the halt is
        lifted."""
        restart, self._due = self._due, None
        if restart is not None:
            await self._start_now(restart)

    async def close(self) -> None:
        """Cancel the run, if any, or its wait to start again, wait for it to end, and start
        nothing from then on."""
        self._closed = True
        self.forget_wait()
        try:
            await self._wait.close()
        finally:  # Cancelled meanwhile, the run is still stopped.
            await self._turns.close()

    @property
    def _waits(self) -> bool:
        """Whether work not asked for waits: held, already running, waiting to start again
        itself or halted."""
        waiting = self._waiting and not self._lane_wait
        habitat = self._find_habitat_needs() is not None
        return self._held or self.running or waiting or habitat or self._parts.gate.halted()

    async def _start_asked(self) -> None:
        """Start a run the user asked for, started by the span current, the command's: drop the
        wait to start again of a run the usage limit or an outage stopped, which this run
        replaces, run the tasks waiting in the lanes that start by themselves, and start the work
        lane's turn, lifting a hold."""
        self.forget_wait()
        self._kick_lanes()
        await self._start(current_span(), asked=True)

    def _kick_lanes(self) -> None:
        """Run the tasks waiting in the lanes that start by themselves, if there are any."""
        if self._parts.lanes is not None:
            self._parts.lanes.kick()

    async def _start(self, cause: Span, *, asked: bool) -> None:
        """Start the work lane's turn, started by ``cause``, if there is work, unless closed.
        The user ``asked`` lifts a hold, and a halt or a run already running refuses them;
        otherwise a hold, a running run or a halt keeps it waiting."""
        work = self._startable(asked=asked)
        if work is not None:
            await self._turns.start(self._run(work, cause))

    def _startable(self, *, asked: bool) -> WorkLane | None:
        """The work lane, if :meth:`_start` would start its turn now; the user ``asked`` lifts a
        hold, and is refused while the session is halted."""
        work = self._parts.work
        assert work is not None  # Work needs agents.
        if self._closed:
            return None
        if asked:
            # The session may have halted since the command was admitted, as it was saved.
            self._parts.gate.check()
            self._held = False
        elif self._waits:
            return None
        next_work = work.next_work()
        if next_work is None or self._on_paused_runtime(next_work):
            return None
        return work

    def _on_paused_runtime(self, task_id: str) -> bool:
        """Whether task ``task_id``'s role runs on the runtime paused now, if any."""
        if self._paused is None:
            return False
        role = self._board.get(task_id).task.role
        return self._agents.runtime(role) == self._paused.runtime

    async def _run(self, work: WorkLane, cause: Span) -> None:
        """Run ``work``'s tasks, their spans linked to ``cause``, what started the run, then, if
        a runtime's usage limit or API not answering stopped them, wait to start again, after
        the backoff of the outage the work lane noted, for the latter."""
        with use_span(cause):
            end = await work.run(self._on_paused_runtime)
        if end not in ("limited", "api_unavailable"):
            return
        stop = work.runtime_stop
        assert stop is not None  # A runtime stopped the run.
        # Read now: a lane's agent on that runtime may end its run without it across the await.
        outage = self._outages.of(stop.runtime)
        await self._wait.stop()  # The work lane's pause takes a lane's place.
        if end == "limited":
            self._wait_for_reset(stop, cause)
        else:
            assert outage is not None  # The work lane noted it as the run stopped.
            self._wait_out(stop, outage, cause)

    def _decide_pause(self, stop: RuntimeStop, outage: Outage | None) -> tuple[Paused, str]:
        """How long ``stop`` pauses its runtime, and what's said of it: until the usage limit's
        reset, or, for ``outage``, after the backoff at its level unless the failure says when."""
        pause = self._pause
        at = choose_resume_time(stop, outage, self._parts.usage(), pause.now(), pause.waits)
        if outage is None:
            return Paused(at, PAUSED_FOR_USAGE_LIMIT, stop.runtime), paused_note(at, stop.name)
        note = outage_paused_note(at, outage.error, stop.name)
        return Paused(at, PAUSED_FOR_API_UNAVAILABLE, stop.runtime), note

    def _wait_for_reset(self, stop: RuntimeStop, cause: Span) -> None:
        """Say when the run the usage limit ``stop`` tells stopped, started by ``cause``, starts
        again, and start it then."""
        paused, note = self._decide_pause(stop, None)
        self._pause_until(paused, note, _Restart(cause, RESUMING_NOTE))

    def _wait_out(self, stop: RuntimeStop, outage: Outage, cause: Span) -> None:
        """Say when the run ``outage``, as ``stop`` tells it, stopped, started by ``cause``,
        starts again, and start it then."""
        paused, note = self._decide_pause(stop, outage)
        self._pause_until(paused, note, _Restart(cause, outage_resuming_note(stop.name)))

    def _pause_until(self, paused: Paused, note: str, restart: _Restart) -> None:
        """Say ``note`` about the run that just stopped, and start it again as ``restart`` says
        once it's ``paused`` no longer."""
        stopped = self._turns.turn
        assert stopped is not None  # This runs as the turn stopped.
        self._wait_until(paused, note, restart, stopped)

    def _wait_until(
        self, paused: Paused, note: str, restart: _Restart, stopped: asyncio.Task[object] | None
    ) -> None:
        """Say ``note``, and start again as ``restart`` says once it's ``paused`` no longer and
        the ``stopped`` turn, if any, has ended."""
        self._parts.post(Notice(message=note))
        self._waiting, self._lane_wait = True, not restart.work
        self._pause_as(paused)
        self._wait.start(self._start_again(stopped, paused.until, restart))

    def _pause_as(self, paused: Paused | None) -> None:
        """Note the run waiting to start again is ``paused`` so, or none is, telling of it if
        that changed."""
        changed = paused != self._paused
        self._paused = paused
        if changed:
            self._parts.paused_changed()

    async def _start_again(
        self, stopped: asyncio.Task[object] | None, at: datetime, restart: _Restart
    ) -> None:
        """Once the ``stopped`` turn, if any, has ended, wait until ``at``, then start the run
        again as ``restart`` says, or once the halt lifts if the session is halted then."""
        try:
            if stopped is not None:
                await asyncio.wait([stopped])
            pause = self._pause
            await pause.sleep(max(timedelta(), at - pause.now()))
        except Exception:  # Failed, it no longer keeps work waiting; reported as it goes on.
            self._waiting = False
            self._pause_as(None)
            raise
        self._waiting = False
        if self._parts.gate.halted():
            self._due = restart
            return
        await self._start_now(restart)

    async def _start_now(self, restart: _Restart) -> None:
        """Start the run the usage limit or an outage stopped again, as ``restart`` says, if
        nothing keeps it waiting and work is left, and say so; either way it's paused no longer,
        so the other lanes start their tasks again."""
        self._pause_as(None)
        self._kick_lanes()
        if not restart.work:  # A lane's pause: run what a wake meanwhile was kept from.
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
        desk = self._parts.desk
        assert desk is not None  # The work lane runs agents.
        return desk.agents


def _posting(post: Callable[[Event], None]) -> Callable[[Event], Awaitable[None]]:
    """Publishing that ``post``s each event."""

    async def publish(event: Event) -> None:
        post(event)

    return publish
