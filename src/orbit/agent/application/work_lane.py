"""The work lane: the board's tasks, run one at a time through a new agent each.

After each task that completes, the verification steps run until one fails; a failure adds a
task to fix it right after the failed one. Work that passes lands, and the review lane, if any,
hears how each task ended, as the triggers do: ``task_landed`` for work that landed, raised by
the review lane while there's one, and ``task_finished`` for every task that ended. While a set
holds merges, a task's verified work is committed in the coder's tree and waits there, unmerged
and unreviewed, but a fix for a set held, which merges with the work stacked beneath it; once no
hold is left, the work waiting lands, in order, and is told of as landed then; the work waiting is
saved with the session, at each change, and taken on again as the session opens. A blocking
finding's fix merges despite the holds too. A chain of
fixes for a set held that ends without merging is told to the holds, which queue the next. A
landing that changes the project's config has its checks read again and used from the next task
on, the startup check running again over task checks that changed; one that changes the habitat's
inputs marks it stale and starts its rebuild, without waiting for it. A run stops at a task its
agent couldn't do for the usage limit or for the API not answering, as the launcher of its role's
runtime tells its error, at a fix that ends in error, which must run before anything puts its
work aside, once the session halts, before a task its caller holds back, and, with habitats on,
at a task whose agent asked for what the habitat lacks, which waits for the habitat, then reruns
first on the work it left.
"""

import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Literal

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.coder_slots import CoderSeat
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds
from orbit.agent.application.habitat_waits import HabitatWaits
from orbit.agent.application.landing import Lander, Landing, Refusal, RefuseChanges, Stacked
from orbit.agent.application.lane_runner import is_always_ready, runtime_stop
from orbit.agent.application.lanes import OPEN_GATE, Background, SessionGate, StoppableRun
from orbit.agent.application.memory_gate import MemorySeat
from orbit.agent.application.merge_holds import MergeHolds
from orbit.agent.application.outcomes import Outcome, UserStop, ended, run_task_to_end
from orbit.agent.application.ports import ChecksUnreadable, CoderTree, TreeFailed
from orbit.agent.application.record_moves import RecordMoves
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.role_workspace import place_for
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.startup_check import StartupCheck
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import Changed, Tasks, unchanged
from orbit.agent.application.triggers import TriggerEngine
from orbit.agent.application.verifier import Failure, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import (
    CONFIG_PATH,
    ConfiguredChecks,
    word_steps_changed,
    word_unchecked,
    word_unreadable,
)
from orbit.agent.domain.commits import commit_message, has_commit_of_any
from orbit.agent.domain.contract_changes import ESCALATED_REASON, word_fix_withheld
from orbit.agent.domain.endings import (
    STOPPED_BY_YOU,
    WORK_GONE,
    end_unverified,
    gave_up,
)
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.merge_holds import holding_sets
from orbit.agent.domain.pair_integration import (
    LANDING_CONFLICT,
    LANDING_GONE,
    LANDING_HALTED,
    LANDING_HELD,
    Rebase,
    describe_parked_hold,
    word_parked_work_kept,
)
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.sessions import SavedParked, SavedWaiting
from orbit.agent.domain.usage_limits import FIX_ERROR_NOTE, Outages, RuntimeStop, clears_outage
from orbit.agent.domain.verification import (
    CheckSet,
    FallbackFixes,
    Killed,
    fix_prompt,
)
from orbit.execution.cancelling import stop, waited_out
from orbit.execution.racing import Interrupted, run_unless
from orbit.protocol import (
    CHECKS_EXHAUSTED,
    CUT_SHORT_STATUSES,
    GIT_FAILED,
    INVALID,
    ErrorOccurred,
    MergeHold,
    MergeResult,
    Notice,
    TaskMerged,
    TaskSpec,
    TaskStarted,
    TaskState,
)
from orbit.tracing import AttributeKey, NoSpan, Span, current_span

RunEnd = Literal["finished", "cancelled", "limited", "api_unavailable", "fix_failed", "habitat"]
"""Why a run ended: no task was left to run, one was cancelled, an agent hit its runtime's usage
limit or found its runtime's API not answering, a fix ended in error, or an agent asked for what
the habitat lacks."""

Seating = Literal["seated", "unneeded", "dropped"]
"""How seating a task for a coder's slot ended: it may run, the board's next task stopped
needing a slot, or the run's place in line was dropped from outside the lane, as when the user
stops the run or its workspace closes or switches sessions."""


async def _not_rechecked() -> None:
    """Run no startup check again: there's none to run."""


@dataclass(frozen=True)
class Beside:
    """What runs beside the work lane: the review lane, if any, and the startup check, if any,
    whose panel each task takes over; the session's ``gate``, which stops a run halted before
    its next task; its seat at the ``coders``' slots, if any, which a task whose role works in
    the worktree takes one of before it starts; the ``tracing`` of its tasks; the ``records``
    moves, if any, which move a record a task names whose number another took before the task
    runs; the roles whose tasks run ``elsewhere``, in lanes that start by themselves; the
    ``disabled`` roles, whose tasks run nowhere; each runtime's ``outages``, shared with the
    lanes that start by themselves, in which a run notes the runtime that stopped it and the
    runtimes whose agents ended their runs without an outage; the ``triggers``, if any,
    which hear how each task ended, and of its landing while there's no review lane to raise
    it; the named ``sets``' runs, if any, whose panel each task takes over too; the ``holds``
    on merges, if any, which keep a task's work waiting in the tree; ``save``, which saves
    the session as the work waiting changes; ``recheck``, which runs the startup check
    again over the task checks a landing changed; its place at the ``memory`` gate, if
    any, which a task holding a coder's slot passes before it starts; the ``habitats``'
    rebuilds, if habitats are enabled, which each landing tells where the base was before it;
    the ``waits`` for the habitat, if habitats are enabled, which a task asking for what the
    habitat lacks waits in, rerunning first, its tree kept, once the habitat has it; and
    ``ready``, whether a task of a role may start, as the repository's habitat allows, those of
    the others waiting on the board."""

    review: ReviewLane | None = None
    startup: StartupCheck | None = None
    gate: SessionGate = OPEN_GATE
    coders: CoderSeat | None = None
    tracing: TaskTracing = field(default_factory=TaskTracing)
    records: RecordMoves | None = None
    elsewhere: frozenset[str] = frozenset()
    disabled: frozenset[str] = frozenset()
    outages: Outages = field(default_factory=Outages)
    triggers: TriggerEngine | None = None
    sets: SetRuns | None = None
    holds: MergeHolds | None = None
    save: Changed = unchanged
    recheck: Callable[[], Awaitable[None]] = _not_rechecked
    memory: MemorySeat | None = None
    habitats: HabitatRebuilds | None = None
    waits: HabitatWaits | None = None
    ready: Callable[[str], bool] = is_always_ready


@dataclass(frozen=True)
class _Waiting:
    """Verified work waiting in the coder's tree for merges to resume: the ``count`` of commits
    of the task that ended as ``state``, and their ``subjects``, oldest first, which find them
    after a rebase; none if they aren't known."""

    state: TaskState
    count: int
    subjects: tuple[str, ...]

    @property
    def stacked(self) -> Stacked:
        """The work as a landing stacks it."""
        return self.state.id, self.subjects


@dataclass(frozen=True)
class _Parked:
    """A paired task's verified work, taken off the tree's branch until its pair, ``pair_id``,
    passes its integration check: the work of the task that ended as ``state``, its commits
    after ``start`` up to ``tip``, by their ``subjects``, oldest first, kept on the ref ``ref``,
    parked as the base was at ``base``."""

    pair_id: str
    state: TaskState
    start: str
    tip: str
    base: str
    subjects: tuple[str, ...]
    ref: str

    @property
    def waiting(self) -> _Waiting:
        """The work as it waits to land, once brought back onto the tree."""
        return _Waiting(self.state, len(self.subjects), self.subjects)


class WorkLane:
    """Runs ``tasks``' tasks through ``desk``'s agents, checked by ``verifier``.

    Reviews are left to ``beside``'s review lane, when there's one, the tasks of the roles it
    says run elsewhere to their own lanes, and the tasks of the roles it says are disabled on
    the board, unrun. :meth:`run` is meant to run as
    a task of its own: cancelling it cancels the task running, and the cancel goes on once that
    task has ended. The user's stop, :meth:`stopped_by_user`, cancels only the agent's run, and
    the run ends by itself: work the agent finished before the stop is still settled, and
    lands. A task whose role works in the worktree takes a slot at ``beside``'s coders, waiting
    in line for one, before it starts, and gives it back once it has ended, however it does; the
    user's stop leaves the line. Each task is traced, from before it
    waits for a slot until its status is final, with ``beside``'s tracing, linked to the span
    current as its run started: what started the run.
    """

    def __init__(
        self,
        desk: AgentDesk,
        tasks: Tasks,
        verifier: Verifier,
        beside: Beside,
    ) -> None:
        self._desk = desk
        self._tasks = tasks
        self._board = tasks.board
        self._verifier = verifier
        self._publish = desk.publish
        self._review = beside.review
        self._startup = beside.startup
        self._gate = beside.gate
        self._coders = beside.coders
        self._tracing = beside.tracing
        self._records = beside.records
        self._elsewhere = beside.elsewhere
        self._disabled = beside.disabled
        self._ready = beside.ready
        self._outages = beside.outages
        self._triggers = beside.triggers
        self._sets = beside.sets
        self._holds = beside.holds
        self._save = beside.save
        self._recheck_startup = beside.recheck
        self._memory = beside.memory
        self._habitats = beside.habitats
        self._waits = beside.waits
        self._waiting: list[_Waiting] = []  # The work waiting in the tree, in the order it lands.
        # Pair side's task id -> its work parked off the tree until its pair's check passes.
        self._parked: dict[str, _Parked] = {}
        # The work that landed stacked beneath a task's, each with its last commit, if still
        # there, until told of.
        self._stacked: list[tuple[TaskState, str | None]] = []
        self._tree_lock = asyncio.Lock()  # Held by a task working in the tree, or a landing.
        self._releasing = Background("landing", desk.publish)
        self._rearming = Background("pair landing", desk.publish)
        self._seated = False  # The run holds a coder's slot, for the task about to run or running.
        # Task id -> the commit it merged into the base, until reported.
        self._landed: dict[str, str] = {}
        # The fixes for sets held whose work merged, running their sets again, until reported.
        self._fixes_landed: set[str] = set()
        self._starts: dict[str, str] = {}  # Task id -> the tree's head when it started.
        # Fixes queued per step along each chain, kept across runs so a restart can't reset
        # the cap.
        self._fallbacks = FallbackFixes()
        self._running = False  # A run is going.
        # The agent's run of the current task, and whether the user stopped the run going now.
        self._agent = StoppableRun[Outcome]()
        self._current: str | None = None  # The task running, until the review lane hears of it.
        self._short_of_memory: str | None = None  # The task waiting for free memory to start.
        # The task a run stopped at, which the next one runs first: a fix must run before
        # another task puts its work aside.
        self._resume: str | None = None
        self._runtime_stop: RuntimeStop | None = None  # The failure that last stopped a run.

    def reset(
        self,
        waiting: Sequence[SavedWaiting] = (),
        habitat_wait: HabitatWait | None = None,
        parked: Sequence[SavedParked] = (),
    ) -> None:
        """Forget the fix counts, the task a run stopped at and what its tasks landed and
        started from, of the session left, whose task ids the next one reuses, and take on the
        work the session opened saved ``waiting``, in the order it lands, its paired work
        ``parked``, in the order it parked, and its ``habitat_wait``, if any, when habitats are
        enabled. The session left keeps its own work waiting and parked, as it was saved as the
        switch began, to land once it's open again."""
        if self._waits is not None:
            self._waits.restore(habitat_wait)
        self._fallbacks = FallbackFixes()
        self._resume = None
        self._landed.clear()
        self._fixes_landed.clear()
        self._starts.clear()
        self._waiting = [_Waiting(each.state, each.count, each.subjects) for each in waiting]
        self._stacked.clear()
        self._parked = {each.task_id: _load_parked(each) for each in parked}

    async def recheck_habitat(self) -> None:
        """Rerun the task the session opened saved waiting for the habitat, if the habitat was
        proven anew meanwhile, or note its failure if it broke, when habitats are enabled."""
        if self._waits is not None:
            await self._waits.recheck()

    @property
    def waiting_to_merge(self) -> tuple[str, ...]:
        """The ids of the tasks whose verified work waits in the tree for merges to resume, in
        the order it lands."""
        return tuple(waiting.state.id for waiting in self._waiting)

    @property
    def waiting(self) -> tuple[SavedWaiting, ...]:
        """The verified work waiting in the tree for merges to resume, in the order it lands,
        as the session saves it."""
        return tuple(
            SavedWaiting(state=each.state, count=each.count, subjects=each.subjects)
            for each in self._waiting
        )

    @property
    def parked(self) -> tuple[SavedParked, ...]:
        """The paired work parked off the tree until its pairs pass their integration checks,
        in the order it parked, as the session saves it."""
        return tuple(_describe_parked(task_id, each) for task_id, each in self._parked.items())

    @property
    def habitat_wait(self) -> HabitatWait | None:
        """The task's wait for the habitat, as the session saves it; none while no task
        waits, or habitats are off."""
        return None if self._waits is None else self._waits.wait

    def release(self) -> None:
        """Land the work waiting, in the background, as no hold is left, once no task works in
        the tree, unless the session is halted, as lifting the halt does again, or the holds
        kept are unread, as reading them does, as :meth:`_landable` says; and tell the pairs
        again of the paired work parked, as :meth:`_note_parked_again` does, once it may land."""
        if self._gate.halted():
            return
        if self._waiting:
            self._releasing.start(self._land_waiting())
        if self._parked and self._find_landing_refusal() is None:
            self._rearming.start(self._note_parked_again())

    async def stop_releasing(self) -> None:
        """Stop landing the work waiting, and telling the pairs of the work parked, if either
        runs, and wait for them to stop."""
        await self._releasing.stop()
        await self._rearming.stop()

    async def _note_parked_again(self) -> None:
        """Tell the pair of each paired task whose work is parked, while the pair works, that
        it's parked, so a pair whose landing a hold or a halt refused checks and lands again."""
        mail = self._desk.peer_mail
        for task_id in tuple(self._parked):
            pairing = await mail.find_pairing(task_id)
            if pairing is not None:
                await mail.note_parked(pairing)

    def stopped_by_user(self) -> bool:
        """Stop the run going now, as the user asked: cancel the agent's run of its task, which
        that task says, and run no other, ending its task's wait for memory but not the
        session's other runs'; returns whether a run was going."""
        if not self._running:
            return False
        self._agent.stop()
        if self._coders is not None:
            self._coders.drop()
        if self._memory is not None and self._short_of_memory is not None:
            self._memory.drop(self._short_of_memory)
        return True

    @property
    def current(self) -> str | None:
        """The task the run is on or, before it picks one, the one it will pick; none when
        there's none."""
        return self._current or self.next_work()

    @property
    def runtime_stop(self) -> RuntimeStop | None:
        """The failure, on its runtime, that last stopped a run for a usage limit or the API
        not answering; none before one did."""
        return self._runtime_stop

    @property
    def waiting_for_coder(self) -> int | None:
        """Where the run waits in line for a coder's slot, 1 next; none if it doesn't."""
        return None if self._coders is None else self._coders.position

    @property
    def coders_busy(self) -> int | None:
        """How many coders hold the slots the run waits in line for; none if it doesn't wait."""
        coders = self._coders
        if coders is None or coders.position is None:
            return None
        return coders.busy

    def next_work(self, tried: Collection[str] = ()) -> str | None:
        """The next task for the work lane, the one a run stopped at first, or else the one
        waiting for the habitat; the roles of the review lane, if there is one, and of the lanes
        that start by themselves run there, the disabled roles' run nowhere, and those of the
        roles the habitat isn't ready for wait."""
        reviews = self._review.roles if self._review is not None else frozenset()
        exclude = self._elsewhere | reviews | self._disabled | self._find_unready_roles()
        first = self._resume or self._find_waiting_task()
        return self._board.next_runnable(skip=tried, exclude=exclude, first=first)

    def _find_unready_roles(self) -> frozenset[str]:
        """The roles of the board's tasks that the habitat isn't ready for."""
        ready = self._ready
        return frozenset(t.task.role for t in self._board.tasks if not ready(t.task.role))

    def _find_waiting_task(self) -> str | None:
        """The task waiting for the habitat, which reruns first; none if none waits."""
        wait = None if self._waits is None else self._waits.wait
        return None if wait is None else wait.task_id

    @property
    def disabled_waiting(self) -> str | None:
        """The role of the first task still to run whose role is disabled, which no run runs;
        none if there's no such task."""
        task_id = self._board.next_runnable(roles=self._disabled)
        return None if task_id is None else self._board.get(task_id).task.role

    async def run(self, held: Callable[[str], bool] = lambda _: False) -> RunEnd:
        """Run the tasks waiting, in order but the one the last run stopped at first, until
        none are left or the next is one ``held`` holds back by its id, left waiting, which ends
        it as finished, the user stops one, the session halts, which ends it as cancelled, or one
        ends in error for its runtime's usage limit or API not answering, noted as the
        :attr:`runtime_stop`, or as a fix; returns which. Any other cancel goes on once the task
        running has ended. Each task's span links to the span current now."""
        self._running = True
        self._agent.reset()
        try:
            return await self._run_tasks(current_span(), held)
        finally:
            self._running = False

    async def _run_tasks(self, cause: Span, held: Callable[[str], bool]) -> RunEnd:
        """Run the tasks waiting, as :meth:`run` does, their spans linked to ``cause``, what
        started the run, up to one ``held`` holds back; returns why the run ended."""
        tried: set[str] = set()
        try:
            while (task_id := self.next_work(tried)) is not None:
                if self._gate.halted():  # It may have halted as the last task ended.
                    return "cancelled"
                if held(task_id):
                    return "finished"
                model = self._model(task_id)
                with self._tracing.task(self._board, task_id, model, (cause,)):
                    end = await self._take(task_id, tried)
                if end is not None:
                    return end
            return "finished"
        finally:
            self._unseat()  # A slot kept for a task that never ran.

    def _model(self, task_id: str) -> str | None:
        """The model task ``task_id`` is launched with, the one its own settings name; none if
        they name none, as its role's model is a default for tasks orbit queues, not a
        fallback at launch."""
        return self._board.get(task_id).task.settings.model

    async def _take(self, task_id: str, tried: set[str]) -> RunEnd | None:
        """Seat task ``task_id`` and run it, as :meth:`_run_seated` does; the run goes on,
        picking its next task again, if the board stopped needing a slot as it waited for one,
        unless the user stopped it, and ends cancelled if its place in line was otherwise
        dropped. A slot is given back once a task has run, and kept for the next task if this
        one didn't."""
        seating = await self._seat(task_id, tried)
        if seating != "seated":
            return None if seating == "unneeded" and not self._agent.stopped else "cancelled"
        try:
            return await self._run_seated(task_id, tried)
        finally:
            if task_id in tried:
                self._unseat()

    async def _seat(self, task_id: str, tried: set[str]) -> Seating:
        """Take a coder's slot for task ``task_id``, waiting in line for one as
        :meth:`_wait_in_line` does, if its role takes one and no slot is held already, or else
        give back any held, then wait for free memory as :meth:`_wait_for_memory` does; returns
        whether it may run or, if not, why not."""
        coders = self._coders
        if coders is None or not self._takes_slot(task_id):
            self._unseat()
            return "seated"
        seating: Seating = "seated" if self._seated else await self._wait_in_line(coders, tried)
        if seating != "seated" or self._memory is None:
            return seating
        return await self._wait_for_memory(self._memory, task_id, tried)

    async def _wait_for_memory(self, memory: MemorySeat, task_id: str, tried: set[str]) -> Seating:
        """Wait at ``memory`` until enough is free for task ``task_id`` to start, keeping the
        coder's slot meanwhile; returns whether it may, or, if not, who stopped the wait: the
        board, as its next task, among those not ``tried``, is no longer ``task_id``, or
        something outside the lane, which dropped it."""
        self._short_of_memory = task_id
        try:
            raced = await run_unless(memory.wait(task_id), self._leave_board(task_id, tried))
        finally:
            self._short_of_memory = None
        if isinstance(raced, Interrupted):
            return "unneeded"
        return "seated" if raced.result else "dropped"

    async def _leave_board(self, task_id: str, tried: set[str]) -> None:
        """Wait until the board's next task, among those not ``tried``, is no longer
        ``task_id``."""
        while self.next_work(tried) == task_id:
            await self._tasks.moved()

    async def _wait_in_line(self, coders: CoderSeat, tried: set[str]) -> Seating:
        """Take a slot at ``coders``, waiting in line for one; returns whether it took one or,
        if its place in line was dropped, who dropped it: the watch on the board, as the
        board's next task, among those not ``tried``, no longer takes a slot, or something
        outside the lane. The watch has ended, however this ends; its failure, a bug,
        escapes."""
        watch = asyncio.create_task(self._leave_line_unneeded(coders, tried))
        try:
            self._seated = await self._tracing.seat(coders)
        finally:
            await stop(watch)
        if self._seated:
            return "seated"
        # A watch still waiting when stopped didn't drop the place.
        return "dropped" if watch.cancelled() else "unneeded"

    async def _leave_line_unneeded(self, coders: CoderSeat, tried: set[str]) -> None:
        """Drop the run's place in line at ``coders`` once the board's next task, among those
        not ``tried``, takes no slot."""
        while self._takes_slot(self.next_work(tried)):
            await self._tasks.moved()
        coders.drop()

    def _takes_slot(self, task_id: str | None) -> bool:
        """Whether task ``task_id``, if any, is of a role that takes a coder's slot, as the
        session's roles say; one of a role it doesn't have takes none, failing without an
        agent."""
        if task_id is None:
            return False
        role = self._desk.agents.roles.get(self._board.get(task_id).task.role)
        return role is not None and role.takes_coder_slot

    def _unseat(self) -> None:
        """Give back the coder's slot held, if any."""
        if self._seated:
            assert self._coders is not None  # Only a seat takes slots.
            self._seated = False
            self._coders.release()

    async def _run_seated(self, task_id: str, tried: set[str]) -> RunEnd | None:
        """Run task ``task_id``, noted among those ``tried``, unless the session halted or the
        board changed as it waited for a slot, then why the run ends, as :meth:`_end_at` says;
        none if the run goes on, picking its next task again."""
        if self._gate.halted() or self.next_work(tried) != task_id:
            return None
        tried.add(task_id)
        self._resume = None
        started = self._board.get(task_id)
        outcome = await self._run_task(task_id)
        return await self._end_at(started, outcome)

    async def _end_at(self, started: TaskState, outcome: Outcome) -> RunEnd | None:
        """Why the run ends at the task that was ``started``, as it was then, which ended in
        ``outcome``: it was cancelled or stopped, its agent asked for what the habitat lacks, or
        the run stops at its error, to run it first next time; none if the run goes on."""
        if outcome.status == "cancelled" or self._agent.stopped:
            return "cancelled"
        if await self._wait_for_habitat(started.id, outcome):
            return "habitat"
        if outcome.status == "error" and (end := await self._stop_at(started, outcome)):
            self._resume = started.id
            return end
        return None

    async def _wait_for_habitat(self, task_id: str, outcome: Outcome) -> bool:
        """Have task ``task_id``, which ended in ``outcome``, wait for the habitat if its agent
        asked for what it lacks, or else drop its wait, if any, once its rerun ended without
        being cut short, which leaves it to run again, its tree kept; returns whether it
        waits."""
        if self._waits is None:
            return False
        if outcome.habitat is not None:
            await self._waits.ask(task_id, outcome.habitat)
            return True
        if outcome.status not in CUT_SHORT_STATUSES:
            await self._waits.settle(task_id)
        return False

    async def _stop_at(self, started: TaskState, error: Outcome) -> RunEnd | None:
        """Why the run stops at the task that was ``started``, as it was then, which ended in
        ``error``: its agent hit the usage limit or found the API not answering, as its role's
        launcher tells, as :meth:`_stop_for` says, or it was fixing another, said so; none if
        the run goes on."""
        stop = self._failure(started.task.role, error)
        if stop is not None:
            return self._stop_for(stop, error.detail)
        if started.fixes is None:
            return None
        await self._publish(Notice(message=FIX_ERROR_NOTE))
        return "fix_failed"

    def _stop_for(self, stop: RuntimeStop, error: str) -> RunEnd:
        """Why the run stops for ``stop``, noted as the :attr:`runtime_stop` and, with
        ``error``, among the outages: the usage limit, or the API not answering."""
        self._runtime_stop = stop
        self._outages.stopped(stop, error)
        return "limited" if stop.failure.kind == "usage_limit" else "api_unavailable"

    async def _run_task(self, task_id: str) -> Outcome:
        """Run one task through a new agent, as the :attr:`current` one; returns how it
        ended."""
        self._current = task_id
        try:
            return await self._run_current(task_id)
        finally:
            self._current = None

    async def _run_current(self, task_id: str) -> Outcome:
        """Run task ``task_id`` through a new agent, then tell the review lane how it ended;
        returns how it did. The lane stopping tells the review lane only of work that landed,
        which must always be reviewed."""
        run = partial(self._run_started, task_id)
        stop = UserStop(STOPPED_BY_YOU, self._cancelled)
        state = self._board.get(task_id)  # Taken now: the task may be removed once it finishes.
        outcome: Outcome | None = None
        try:
            outcome = await run_task_to_end(self._tasks, task_id, run, stop, self._publish)
            return outcome
        finally:
            await self._report_to_review(state, outcome)

    async def _run_started(self, task_id: str) -> Outcome:
        """How started task ``task_id``'s run through an agent ended; anything unexpected
        escapes."""
        await self._start(task_id)
        return await self._run_agent(task_id)

    async def _cancelled(self) -> None:
        """The task running was cancelled: mark the step in progress cancelled."""
        await self._verifier.cancel()

    async def _start(self, task_id: str) -> None:
        """Say task ``task_id``, marked running, started, with every verification step pending
        again."""
        if self._startup is not None:
            self._startup.release_panel()
        if self._sets is not None:
            self._sets.release_panel()
        await self._verifier.reset()
        await self._publish(TaskStarted(task_id=task_id))

    async def _report_to_review(self, state: TaskState, outcome: Outcome | None) -> None:
        """Tell the review lane the commit the task that was ``state`` merged, if any, or else,
        if it finished in ``outcome`` rather than being cut short, that it ended, the triggers
        that it finished, if it did, and the holds, if it's a fix that didn't land. The task is
        told of as it ended, without looking it up: a task is published as finished before the
        save that follows, and one removed in that window is reviewed all the same."""
        await self._report_stacked()
        commit = self._landed.pop(state.id, None)
        fix_landed = state.id in self._fixes_landed
        self._fixes_landed.discard(state.id)
        # Cut short, or waiting for the habitat: only work that landed is told of, reviewed.
        if outcome is None or outcome.habitat is not None:
            if commit is not None:
                await self._report_landed(state, commit, current_span())
            return
        ended = state.model_copy(update={"status": outcome.status})
        await self._report_end(ended, commit, self._failure(state.task.role, outcome))
        if not fix_landed:
            await self._report_unlanded_fix(ended)

    async def _report_unlanded_fix(self, state: TaskState) -> None:
        """Tell the holds, if any, that the task that ended as ``state`` ended without its work
        merging, in case it's a fix for a set held; not if it was cancelled or ended in error,
        either of which leaves it to run again."""
        if self._holds is not None and state.status not in CUT_SHORT_STATUSES:
            await self._holds.hear_unlanded_fix(state)

    async def _report_end(
        self, state: TaskState, commit: str | None, stop: RuntimeStop | None
    ) -> None:
        """Tell the review lane that the task that ended as ``state`` landed ``commit``, if it
        did, or else that it ended, stopped by its runtime's limit or an outage, ``stop``, if
        one did, which leaves it for a run to start with; and the triggers that it finished."""
        if commit is not None:
            await self._report_landed(state, commit, current_span())
        elif self._review is not None and not self._is_held(state.id):
            await self._review.ended(state, stop)
        if self._triggers is not None:
            self._triggers.run(await self._triggers.finished(state))

    def _is_held(self, task_id: str) -> bool:
        """Whether task ``task_id``'s verified work waits to land: in the tree, for merges to
        resume, or parked for its pair's integration check; it's told of as it lands."""
        parked = (each.state.id for each in self._parked.values())
        return task_id in (*self.waiting_to_merge, *parked)

    async def _report_landed(self, state: TaskState, commit: str, span: Span) -> None:
        """Tell the review lane, which raises ``task_landed``, that the task that ended as
        ``state`` landed ``commit``, counting the findings it fixed on ``span``, or the triggers
        themselves while there's no review lane."""
        if self._review is not None:
            await self._review.landed(state, commit, span)
        elif self._triggers is not None:
            self._triggers.run(await self._triggers.landed(state, commit))

    async def _run_agent(self, task_id: str) -> Outcome:
        """Run task ``task_id`` through a new agent in its role's workspace and land its work;
        a fallback queues a fix for a fresh one."""
        # A fix carries on from the work it fixes, as a task the habitat held does from its own.
        keep = self._board.get(task_id).fixes is not None or self._has_wait(task_id)
        where = self._workspace(task_id)
        guard: AbstractAsyncContextManager[None] = (
            self._tree_lock if where == "worktree" else nullcontext()
        )
        try:
            contract = await self._find_contract(task_id)
            async with guard, place_for(where, self._desk, keep, contract=contract) as place:
                await self._note_start(task_id)
                return await self._run_prepared(task_id, place)
        finally:
            self._starts.pop(task_id, None)

    async def _find_contract(self, task_id: str) -> Contract | None:
        """The contract task ``task_id``'s containers mount, while it's a side of a working
        pair, or fixes one; none otherwise."""
        pairing = await self._desk.peer_mail.find_pairing(task_id)
        return None if pairing is None else pairing.contract

    def _has_wait(self, task_id: str) -> bool:
        """Whether task ``task_id`` waited for the habitat, so it reruns on the work it left."""
        return self._waits is not None and self._waits.has_wait(task_id)

    async def _run_prepared(self, task_id: str, place: RunPlace) -> Outcome:
        """Run task ``task_id``, its workspace readied at ``place``, its root on the host, through
        a new agent and land its work, as :meth:`_run_agent` does."""
        root = place.root
        unready = await self._end_unready_fix(task_id)
        if unready is not None:
            return unready
        await self._move_records(task_id, root)
        task = self._board.get(task_id).task
        verifier = self._verifier
        before = await verifier.state_before(task, root)
        with self._tracing.run() as run:
            fixing = self._fallbacks.find_target(task_id)
            agent = AgentRun(task_id, self._tasks, verifier, self._desk, fixing)
            rerun = None if self._waits is None else self._waits.rerun_prompt(task_id, task.prompt)
            if rerun is not None:
                agent.replace_prompt(rerun)
            outcome = await self._agent.run_alone(agent.run(before, root, run, place))
            self._heard_from(task.role, outcome)
            return await self._settle(task_id, outcome, root, before)

    def _heard_from(self, role: str, outcome: Outcome) -> None:
        """Forget the outage of ``role``'s runtime, if the session has that role, once an agent
        in it finished its run in ``outcome`` without the API not answering, as its launcher
        tells and :func:`clears_outage` says, however its task ended. The user's stop doesn't
        reach this, as it cancels the agent's run, so it leaves the outage as it is."""
        runtime = self._desk.agents.runtime(role)
        if runtime is not None and clears_outage(self._failure(role, outcome)):
            self._outages.heard_from(runtime)

    def _failure(self, role: str, outcome: Outcome) -> RuntimeStop | None:
        """The failure the launcher of ``role``'s runtime tells in the error a task in it ended
        in, ``outcome``, on that runtime; none if it ended otherwise, the launcher tells none,
        or the session has no such role, whose task fails without an agent."""
        return runtime_stop(self._desk.agents, role, outcome)

    async def _settle(self, task_id: str, outcome: Outcome, root: str, before: object) -> Outcome:
        """What task ``task_id``'s run ending in ``outcome`` at ``root``, where the tree was
        ``before`` as it started, comes to: its completed work lands, and a fallback queues a
        fix. The user's stop doesn't reach this, as it cancels only the agent's run."""
        verifier = self._verifier
        if outcome.status == "completed":
            outcome = await self._land(task_id, outcome, root)
        if outcome.failure is not None and outcome.status == "unverified":
            await self._queue_fix(verifier, task_id, outcome.failure, before)
        return outcome

    async def _use_checks(self, checks: ConfiguredChecks, tree: CoderTree) -> None:
        """Use ``checks`` from the next task on in place of those in use, wholesale, as the
        agents' checks: their setup, in the coder's ``tree``, their named sets, which the sets'
        runs and the holds on merges take on, releasing the holds of sets gone, and their task
        checks, which the verifier asks the agents for as each verification starts, told to
        report them. A run of a set or a verification already going finishes as it started."""
        self._desk.use_checks(checks)
        tree.use_setup(checks.setup)
        await self._use_sets(checks.sets)
        await self._verifier.use_steps()

    async def _use_sets(self, sets: tuple[CheckSet, ...]) -> None:
        """Run the named ``sets`` as triggers name them, and have those that hold merges hold
        them, from now on."""
        if self._sets is not None:
            self._sets.use_sets(sets)
        if self._holds is not None:
            await self._holds.use_sets(holding_sets(sets))

    async def _land(self, task_id: str, outcome: Outcome, root: str) -> Outcome:
        """Commit and merge a completed task's work, when it worked in the coder's tree. A rebase is
        rechecked only if the task's role is verified. The work has landed, for review, only once it
        merged: the task stays completed either way, with the merge's detail."""
        tree = self._desk.agents.tree
        if tree is None or self._workspace(task_id) != "worktree":
            return outcome
        state = self._board.get(task_id)
        message = _message(state, outcome)
        pairing = await self._desk.peer_mail.find_pairing(task_id)
        if pairing is not None:
            await self._hold_for_pair(state, message, pairing)
            return outcome
        if self._held_back(state):
            await self._wait(state, message)
            return outcome
        lander = Lander(tree, self._recheck(state), self._publish_noting, self._refuse_changes())
        landing = await self._land_reloading_checks(
            tree, lambda: self._merge(task_id, lander, message, root)
        )
        if landing.failure is not None:
            return _fail_rebased(landing.failure)
        self._landed_fix(state, landing)
        return outcome

    def _refuse_changes(self) -> RefuseChanges | None:
        """What refuses a coder's landing by the files it changed: the habitat's rebuilds, which
        refuse a change to its Dockerfile, when habitats are enabled; none otherwise."""
        return None if self._habitats is None else self._habitats.refuse_changes

    async def _land_reloading_checks(
        self, tree: CoderTree, land: Callable[[], Awaitable[Landing]]
    ) -> Landing:
        """What landing on ``tree`` with ``land`` came to, the checks read again after it,
        whether or not it merged, if it changed the project's config, as
        :meth:`_reload_checks` says, and the habitat rebuilt if it changed its inputs."""
        before = await self._read_config_base(tree)
        habitat_base = await self._read_habitat_base()
        landing = await land()
        await self._reload_checks(tree, before)
        await self._check_habitat(habitat_base)
        return landing

    async def _read_habitat_base(self) -> str | None:
        """The base's commit before a landing, when habitats are enabled; none otherwise, or if
        git can't tell."""
        return None if self._habitats is None else await self._habitats.read_base()

    async def _check_habitat(self, before: str | None) -> None:
        """Have the habitat rebuilt, when habitats are enabled, if the landing that moved the
        base from ``before`` changed its inputs."""
        if self._habitats is not None:
            await self._habitats.check(before)

    async def _read_config_base(self, tree: CoderTree) -> str | None:
        """The base's commit in ``tree`` before a landing, when one that changes the project's
        config has its checks read again: while the agents can read them; none otherwise."""
        if self._desk.agents.read_checks is None:
            return None
        return await tree.base_commit()

    async def _reload_checks(self, tree: CoderTree, before: str | None) -> None:
        """Use the checks the project's config sets now, as :meth:`_take_checks` does, if the
        commits landed on ``tree``'s base since ``before``, if known, changed the config,
        recording on the landing's span whether they did. A config that can't be read leaves
        the checks as they are, saying why."""
        if before is None:
            return
        changed = await self._config_changed(tree, before)
        span = current_span()
        span.set_attributes({AttributeKey.CHECKS_CONFIG_CHANGED: changed})
        if not changed:
            return
        read = self._desk.agents.read_checks
        assert read is not None  # Only a landing whose checks can be read looks for a change.
        try:
            checks = await asyncio.to_thread(read, self._desk.agents.root)
        except ChecksUnreadable as exc:
            span.set_attributes({AttributeKey.CHECKS_RELOADED: False})
            await self._publish(ErrorOccurred(code=INVALID, message=word_unreadable(str(exc))))
            return
        # Waited out: the checks are used whole or not at all.
        await waited_out(self._take_checks(checks, tree, span))

    async def _config_changed(self, tree: CoderTree, before: str) -> bool:
        """Whether the commits landed on ``tree``'s base since ``before`` changed the project's
        config; not if git can't tell, which is said."""
        try:
            after = await tree.base_commit()
            return after != before and CONFIG_PATH in await tree.changed_files(before, after)
        except TreeFailed as exc:
            message = word_unchecked(str(exc))
            current_span().error(message, exc)
            await self._publish(ErrorOccurred(code=GIT_FAILED, message=message))
            return False

    async def _take_checks(self, checks: ConfiguredChecks, tree: CoderTree, span: Span) -> None:
        """Use ``checks``, read from the config a landing on ``tree`` changed, from the next task
        on, if they differ from those in use, recording on ``span`` whether they did and how many
        task checks they have; task checks that changed are said, and run again as the startup
        check."""
        in_use = self._desk.agents.checks
        reloaded = checks != in_use
        span.set_attributes(
            {
                AttributeKey.CHECKS_RELOADED: reloaded,
                AttributeKey.CHECKS_TASK_CHECKS: len(checks.task_checks),
            }
        )
        if not reloaded:
            return
        await self._use_checks(checks, tree)
        if checks.task_checks != in_use.task_checks:
            await self._publish(Notice(message=word_steps_changed(checks.task_checks)))
            await self._recheck_startup()

    def _held_back(self, state: TaskState) -> bool:
        """Whether the work of the task that is ``state`` waits in the tree rather than
        merging: a hold is on, and it's no fix for a hold on, a set's or a blocking
        finding's."""
        holds = self._holds
        return holds is not None and holds.held and not holds.is_fix(state)

    def _landed_fix(self, state: TaskState, landing: Landing) -> None:
        """Have the set the task that is ``state`` fixes, if it's a fix for a set held, run
        again, if ``landing`` its work merged it."""
        holds = self._holds
        if holds is None or landing.result != "merged":
            return
        fixed = holds.fix_of(state)
        if fixed is not None:
            self._fixes_landed.add(state.id)
            holds.fix_landed(fixed, state.origin)

    def _recheck(self, state: TaskState) -> Verifier | None:
        """What rechecks the work of the task that is ``state`` after a rebase: the verifier,
        if its role is verified and it's still on the board, where the verifier finds it."""
        role = self._desk.agents.roles.get(state.task.role)
        verified = role is not None and role.verify and self._board.find(state.id) is not None
        return self._verifier if verified else None

    async def _wait(self, state: TaskState, message: str) -> None:
        """Commit the work of the task that is ``state`` with ``message`` and leave it waiting
        in the tree, as the holds hold merges, if it made any commit, telling them it waits."""
        tree, holds = self._desk.agents.tree, self._holds
        assert tree is not None and holds is not None  # Only work in the tree is held back.
        await tree.commit(message)
        made = await tree.list_commits(self._starts[state.id], await tree.head())
        if made:
            done = state.model_copy(update={"status": "completed"})
            self._waiting.append(_Waiting(done, len(made), tuple(c.subject for c in made)))
            await self._waiting_changed()

    async def _merge(self, task_id: str, lander: Lander, message: str, root: str) -> Landing:
        """What landing task ``task_id``'s work with ``lander``, committed with ``message`` at
        ``root``, with the work waiting stacked beneath it, came to; work that merged is noted
        as landed, however the landing ends."""
        beneath = tuple(self._waiting)
        stacked = [waiting.stacked for waiting in beneath]
        try:
            return await lander.land(task_id, message, root, self._starts[task_id], stacked)
        finally:
            if lander.merged is not None:
                self._landed[task_id] = lander.merged
            self._take_stacked(beneath, lander.stacked)

    def _take_stacked(self, beneath: Sequence[_Waiting], stacked: Sequence[str | None]) -> None:
        """Note the work waiting ``beneath`` a landing as landed with the ``stacked`` commits,
        each piece's last, if the landing merged it, to be told of in order."""
        if not stacked:
            return
        self._stacked += [(w.state, c) for w, c in zip(beneath, stacked, strict=True)]
        self._waiting = [waiting for waiting in self._waiting if waiting not in beneath]

    async def _report_stacked(self) -> None:
        """Tell of each piece of work that landed stacked beneath another, in order: as landed,
        with its last commit, as :meth:`_report_landed` does, or, its commits dropped as a
        rebase left them empty, as ended with nothing landed. Each finished in an earlier run,
        so the span current, another task's or none, isn't its own, and nothing is counted on
        it."""
        stacked, self._stacked = self._stacked, []
        for state, commit in stacked:
            if commit is None:
                await self._report_unlanded(state)
            else:
                await self._report_landed(state, commit, NoSpan("none"))
        if stacked:
            await self._waiting_changed()

    async def _waiting_changed(self) -> None:
        """Tell the holds that the work waiting changed, and save the session."""
        holds = self._holds
        assert holds is not None  # Work waits, or lands stacked, only in the tree, as holds do.
        holds.changed()
        await self._save()

    async def _land_waiting(self) -> None:
        """Land the work waiting in the tree, in order, once no task works there, unless a
        hold is on again, or the session halted, by then; work that didn't merge is told of as
        ended, with the merge's detail."""
        async with self._tree_lock:
            waiting = tuple(self._waiting)
            if self._landable(waiting):
                landing = await self._land_stacked(waiting)
                await self._report_stacked()
                await self._report_unmerged(waiting, landing)

    def _landable(self, waiting: Sequence[_Waiting]) -> bool:
        """Whether the work ``waiting`` may land now: there's some, the holds on merges are
        known and none is on, and the session isn't halted. Work a session saved waiting lands
        without holds, as when no set holds merges any longer; while the holds kept are unread,
        it waits for them, which tell :meth:`release` once they're read and none is left."""
        holds = self._holds
        held = holds is not None and (holds.held or not holds.is_known)
        return bool(waiting) and not held and not self._gate.halted()

    async def _land_stacked(self, waiting: Sequence[_Waiting]) -> Landing:
        """What landing the work ``waiting`` in the tree came to, as :meth:`_merge_stacked`
        says, the checks read again after it if it changed the project's config."""
        tree = self._desk.agents.tree
        assert tree is not None  # Only work in the tree waits.
        return await self._land_reloading_checks(tree, lambda: self._merge_stacked(tree, waiting))

    async def _merge_stacked(self, tree: CoderTree, waiting: Sequence[_Waiting]) -> Landing:
        """What landing the work ``waiting`` in ``tree`` came to, rechecked after a rebase as
        the last piece's work; what merged is noted as landed, however the landing ends."""
        last = waiting[-1].state
        lander = Lander(tree, self._recheck(last), self._publish_noting, self._refuse_changes())
        stacked = [each.stacked for each in waiting]
        try:
            return await lander.land_stacked(await tree.prepare(True), stacked)
        finally:
            self._take_stacked(waiting, lander.stacked)

    async def _report_unmerged(self, waiting: Sequence[_Waiting], landing: Landing) -> None:
        """Tell of each piece of work ``waiting`` that ``landing`` didn't merge as ended with
        its detail, nothing landed: it stays in the tree, as work that didn't merge does. Each
        piece's merge is published before any piece stops waiting, so no state told of meanwhile
        shows one released before its merge is heard."""
        if landing.result == "merged":
            return
        result, detail = _unmerged(landing)
        for each in waiting:
            merge = TaskMerged(task_id=each.state.id, result=result, detail=detail)
            await self._publish_noting(merge)
        self._waiting = [each for each in self._waiting if each not in waiting]
        for each in waiting:
            await self._report_unlanded(each.state)
        await self._waiting_changed()

    async def _publish_noting(self, merge: TaskMerged) -> None:
        """Publish ``merge``, then note on its task what came of it, so the task says so though
        the event is long gone."""
        await self._publish(merge)
        await self._tasks.note_merge(merge)

    async def _report_unlanded(self, state: TaskState) -> None:
        """Tell the review lane, if any, that the task that ended as ``state``, whose work
        waited, landed nothing after all; the triggers heard it finish as it ended."""
        if self._review is not None:
            await self._review.ended(state)

    def _workspace(self, task_id: str) -> Workspace:
        """Where task ``task_id``'s agent works, as its role says; the coder's tree for a role
        the session doesn't have, as such a task fails without an agent."""
        role = self._desk.agents.roles.get(self._board.get(task_id).task.role)
        return "worktree" if role is None else role.workspace

    async def _note_start(self, task_id: str) -> None:
        """Note the coder's tree's head as task ``task_id`` starts, if it works there, so its
        landing counts the commits its agent makes itself."""
        tree = self._desk.agents.tree
        if tree is not None and self._workspace(task_id) == "worktree":
            self._starts[task_id] = await tree.head()

    async def _move_records(self, task_id: str, root: str) -> None:
        """Move each record task ``task_id`` names whose number another record at ``root``
        took, when there are record moves."""
        if self._records is not None:
            await self._records.move(task_id, root)

    async def _end_unready_fix(self, task_id: str) -> Outcome | None:
        """How task ``task_id`` ends before its agent starts, given up, if it's a fix that
        can't start: withheld, as :meth:`_end_withheld_fix` says; its side's parked work not
        brought back, as :meth:`_restore_parked` says; or the work it fixes gone from the tree;
        none if it may start."""
        withheld = await self._end_withheld_fix(task_id)
        if withheld is not None:
            return withheld
        kept = await self._restore_parked(task_id)
        if kept is not None:
            return ended("gave_up", gave_up(word_parked_work_kept(kept)))
        if not await self._holds_fixed_work(task_id):
            return ended("gave_up", gave_up(WORK_GONE))
        return None

    async def _end_withheld_fix(self, task_id: str) -> Outcome | None:
        """How task ``task_id`` ends before its agent starts, given up with a notice, if it's a
        fix whose chain of fixes started at a side of an escalated pair, where it would run
        unpaired; none otherwise. The pair may have escalated after :meth:`_queue_fix` asked."""
        fixes = self._board.get(task_id).fixes
        if fixes is None:
            return None
        escalated = await self._desk.peer_mail.find_escalated(task_id)
        if escalated is None:
            return None
        await self._publish(Notice(message=word_fix_withheld(fixes, escalated)))
        return ended("gave_up", gave_up(ESCALATED_REASON))

    async def _holds_fixed_work(self, task_id: str) -> bool:
        """Whether the coder's tree, if there is one, still holds the work task ``task_id``
        fixes, if it's a fix: work put aside since is in a stash, and its checks would pass on
        the base without it. The work is the tree's changes, or a commit beyond the base of a
        task in its chain of fixes, the one it fixes and those that one fixes, as
        :func:`has_commit_of_any` finds it, as when that work failed its recheck after a rebase
        and a fix before it changed nothing; other tasks' commits, waiting to merge or left
        unmerged, aren't."""
        tree = self._desk.agents.tree
        fixes = self._board.get(task_id).fixes
        if tree is None or fixes is None:
            return True
        # A fix of a task taken off the board fixes what that task fixed, so its task is there;
        # the walk up the chain stops at any task that isn't.
        chain = [self._board.get(fixed) for fixed in self._board.list_fixed(self._board.get(fixes))]
        return await tree.has_changes() or await _has_commit(tree, chain)

    async def _hold_for_pair(self, state: TaskState, message: str, pairing: Pairing) -> None:
        """Commit the work of the task that is ``state``, a side of ``pairing``'s pair or a fix
        of one, with ``message``, and park it off the tree's branch until the pair passes its
        integration check, telling the pair it's parked."""
        tree = self._desk.agents.tree
        assert tree is not None  # Only work in the tree lands.
        await tree.commit(message)
        done = state.model_copy(update={"status": "completed"})
        parked = _Parked(pairing.pair.id, done, self._starts[state.id], "", "", (), "")
        await self._take_off(tree, pairing.task.task_id, parked)
        await self._desk.peer_mail.note_parked(pairing)

    async def _take_off(self, tree: CoderTree, task_id: str, parked: _Parked) -> None:
        """Park ``parked``'s work, the tree's commits since its start, off the tree's branch for
        the paired task ``task_id``, noting its tip and the base as they are now."""
        tip = await tree.head()
        made = await tree.list_commits(parked.start, tip)
        ref = (await tree.set_aside(parked.start, tip)).ref if made else ""
        subjects = tuple(commit.subject for commit in made)
        base = await tree.base_commit()
        self._parked[task_id] = replace(parked, tip=tip, base=base, subjects=subjects, ref=ref)
        await self._save_parked()

    async def _save_parked(self) -> None:
        """Tell the holds that the paired work parked changed, as their views show it, and save
        the session."""
        holds = self._holds
        assert holds is not None  # Work is parked only in the tree, as holds are kept.
        holds.changed()
        await self._save()

    async def _restore_parked(self, task_id: str) -> str | None:
        """Bring back onto the tree the paired work task ``task_id``, a fix, fixes, if it's
        parked, so it's fixed there, as it was or, if it conflicts there, as when the base
        moved since it parked, with its conflicts left for the fix to resolve; it's parked no
        more once it's there. Returns the ref the work stays parked on if git couldn't bring it
        back; none otherwise."""
        pairing = await self._desk.peer_mail.find_pairing(task_id)
        if pairing is None or self._board.get(task_id).fixes is None:
            return None
        paired = pairing.task.task_id
        parked = self._parked.get(paired)
        if parked is None:
            return None
        if not await self._restore_commits(parked):
            return parked.ref
        del self._parked[paired]
        await self._save_parked()
        return None

    async def _restore_commits(self, parked: _Parked) -> bool:
        """Bring ``parked``'s commits back onto the tree's head for a fix, as
        :meth:`CoderTree.restore_aside` does; returns whether they're there, as they always are
        when there are none."""
        tree = self._desk.agents.tree
        assert tree is not None  # Only work in the tree is parked.
        if not parked.subjects:
            return True
        return await tree.restore_aside(parked.start, parked.tip) != "refused"

    async def _replay_parked(self, parked: _Parked) -> bool:
        """Bring ``parked``'s commits back onto the tree's head; returns whether they replayed
        cleanly, as they always do when there are none."""
        tree = self._desk.agents.tree
        assert tree is not None  # Only work in the tree is parked.
        if not parked.subjects:
            return True
        return await tree.replay_aside(parked.start, parked.tip) == "replayed"

    def is_parked(self, task_id: str) -> bool:
        """Whether the work of the paired task ``task_id``, or of a fix of it, is parked until
        its pair passes its integration check."""
        return task_id in self._parked

    def find_parked_tip(self, task_id: str) -> str | None:
        """The commit the work parked for the paired task ``task_id`` ends at; none if none is
        parked, as once it landed."""
        parked = self._parked.get(task_id)
        return None if parked is None else parked.tip

    @property
    def parked_holds(self) -> tuple[MergeHold, ...]:
        """The holds of the paired work parked until its pairs pass their integration checks, as
        frontends see holds on merges, in the order it parked."""
        return tuple(describe_parked_hold(each.pair_id, each.tip) for each in self._parked.values())

    async def rebase_parked(self, task_id: str) -> Rebase:
        """Move the work parked for the paired task ``task_id`` onto the base, if the base moved
        since it parked, and park it again there, once no task works in the tree; returns what
        came of it."""
        async with self._tree_lock:
            tree = self._desk.agents.tree
            assert tree is not None  # Only work in the tree is parked.
            # Asked afresh once the tree is held: the session may have switched meanwhile.
            parked = self._parked.get(task_id)
            if parked is None or await tree.base_commit() == parked.base:
                return "unmoved"
            await tree.prepare(True)
            before = await tree.head()
            if not await self._replay_parked(parked):
                return "conflict"
            await self._take_off(tree, task_id, replace(parked, start=before))
            return "rebased"

    async def land_parked(self, task_id: str) -> str | None:
        """Land the work parked for the paired task ``task_id``, brought back onto the tree,
        once no task works there, as work waiting lands; returns why it didn't, none once it
        did. Work that doesn't merge is parked again, but for work whose changes are refused,
        which is set aside; work that conflicts on the tree stays parked, and so does work that
        fails to land, as when git fails. Work parked no more by the time the tree is free, as
        when the session switched meanwhile, doesn't land."""
        async with self._tree_lock:
            # Asked afresh once the tree is held: the session may have switched meanwhile.
            if task_id not in self._parked:
                return LANDING_GONE
            refusal = self._find_landing_refusal()
            if refusal is not None:
                return refusal
            return await self._land_parked(task_id)

    def _find_landing_refusal(self) -> str | None:
        """Why paired work may not land now: the session is halted, or merges are held, or
        their holds unread; none if it may."""
        if self._gate.halted():
            return LANDING_HALTED
        holds = self._holds
        if holds is not None and (holds.held or not holds.is_known):
            return LANDING_HELD
        return None

    async def _land_parked(self, task_id: str) -> str | None:
        """Land the work parked for the paired task ``task_id``, as :meth:`land_parked` does,
        the tree held."""
        tree = self._desk.agents.tree
        assert tree is not None  # Only work in the tree is parked.
        parked = self._parked[task_id]
        await tree.prepare(True)
        before = await tree.head()
        if not await self._replay_parked(parked):
            return LANDING_CONFLICT
        # Not held while it lands; kept again if it fails to, so it isn't forgotten while its
        # commits are on the tree.
        del self._parked[task_id]
        try:
            landing = await self._land_stacked([parked.waiting])
        except BaseException:
            self._parked[task_id] = parked
            raise
        await self._report_stacked()
        merged = landing.result == "merged"
        if merged or isinstance(landing.failure, Refusal):
            await self._save_parked()
        else:
            await self._take_off(tree, task_id, replace(parked, start=before))
        return None if merged else _unmerged(landing)[1]

    async def queue_pair_fix(self, task_id: str, prompt: str) -> None:
        """Add a task fixing the work parked for the paired task ``task_id`` as ``prompt`` asks,
        as a fix of the task whose work it is, which brings that work back onto the tree as it
        starts."""
        failed = self._parked[task_id].state
        fix = TaskSpec(prompt=prompt, settings=failed.task.settings, skills=failed.task.skills)
        await self._tasks.change(lambda board: self._add_fix(board, fix, failed.id))

    def _add_fix(self, board: TaskBoard, fix: TaskSpec, fixes: str) -> str:
        """Add ``fix`` to ``board`` as a fix of task ``fixes``, joining the review lane's batch,
        if any; returns its id."""
        fix_id = board.add(fix, fixes=fixes)
        if self._review is not None:
            self._review.joined(fix_id)
        return fix_id

    async def _queue_fix(
        self, verifier: Verifier, task_id: str, failure: Failure, before: object
    ) -> None:
        """Add a task fixing ``failure``'s step right after ``task_id``, which started from the
        tree ``before``, unless its attempts ran out or its chain of fixes started at a side of
        an escalated pair, where a fix would run unpaired, which a notice says. The fix's steps
        are picked by the changes since its chain of fixes started: ``before``, unless
        ``task_id`` is a fix itself, whose chain started earlier."""
        escalated = await self._desk.peer_mail.find_escalated(task_id)
        if escalated is not None:
            await self._publish(Notice(message=word_fix_withheld(task_id, escalated)))
            return
        step, output = failure
        limit = verifier.verification.fallback_fixes
        if self._fallbacks.exhausted(task_id, step.name, limit):
            message = f"Verification step {step.name!r} still fails after {limit} fix attempts."
            await self._publish(ErrorOccurred(code=CHECKS_EXHAUSTED, message=message))
            return
        failed = self._board.get(task_id)
        fix = TaskSpec(
            prompt=fix_prompt(step, output),
            settings=failed.task.settings,
            skills=failed.task.skills,
        )

        def add(board: TaskBoard) -> None:
            fix_id = self._add_fix(board, fix, task_id)
            self._fallbacks.record(fix_id, task_id, step.name, before, failed.fixes)

        await self._tasks.change(add)


def _load_parked(saved: SavedParked) -> _Parked:
    """The paired work ``saved`` parked, as a session saved it."""
    return _Parked(
        saved.pair_id, saved.state, saved.start, saved.tip, saved.base, saved.subjects, saved.ref
    )


def _describe_parked(task_id: str, parked: _Parked) -> SavedParked:
    """The paired task ``task_id``'s work ``parked``, as a session saves it."""
    return SavedParked(
        task_id=task_id,
        pair_id=parked.pair_id,
        state=parked.state,
        start=parked.start,
        tip=parked.tip,
        base=parked.base,
        subjects=parked.subjects,
        ref=parked.ref,
    )


def _unmerged(landing: Landing) -> tuple[MergeResult, str]:
    """What came of ``landing``, which didn't merge, and why, as its merge is told of: a
    recheck that failed after a rebase, as the work was replayed on top, ``rebased``, and
    failed; a refusal, ``blocked``, for its reason."""
    if landing.failure is None:
        assert landing.result is not None  # A landing that didn't fail its recheck merged.
        return landing.result, landing.detail
    if isinstance(landing.failure, Refusal):
        return "blocked", landing.failure.reason
    return "rebased", _fail_rebased(landing.failure).reason


def _fail_rebased(failure: Failure | Killed | Refusal) -> Outcome:
    """How a task whose work failed its recheck after a rebase, with ``failure``, ends: a
    step's failure falls back to a fix, while a step the system killed every time fails the
    task with no fix, as does a landing refused, for its reason."""
    if isinstance(failure, Refusal):
        return Outcome("unverified", reason=failure.reason, detail=failure.reason)
    ending = end_unverified(failure, "after_rebase")
    return Outcome("unverified", ending.carries, reason=ending.reason, detail=ending.detail)


async def _has_commit(tree: CoderTree, states: Sequence[TaskState]) -> bool:
    """Whether ``tree`` has a commit beyond its base that is the work of one of the tasks that
    are ``states``, each committed as a fix of the task it fixes if it is one, as
    :func:`has_commit_of_any` finds it."""
    commits = await tree.list_commits(await tree.base_commit(), await tree.head())
    messages = await tree.messages([commit.id for commit in commits])
    return has_commit_of_any(messages, [(state.task, state.fixes) for state in states])


def _message(state: TaskState, outcome: Outcome) -> str:
    """The message the work of the task that is ``state``, which ended in ``outcome``, is
    committed with."""
    return commit_message(state.task, outcome.summaries, fixes=state.fixes)
