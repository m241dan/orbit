import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from functools import partial
from typing import Literal, TypedDict, assert_never

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.appeals import Appeals
from orbit.agent.application.carried_proofs import read_session_proofs
from orbit.agent.application.coder_slots import CoderSeat
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds
from orbit.agent.application.habitat_waits import HabitatWaits
from orbit.agent.application.landing import (
    Lander,
    Landing,
    LandingRead,
    LandingRefusals,
    RecheckHold,
    Rechecks,
    RecheckUnmade,
    Refusal,
    Stacked,
)
from orbit.agent.application.lane_runner import runtime_stop
from orbit.agent.application.lanes import Background, SessionGate, StoppableRun
from orbit.agent.application.merge_holds import MergeHolds
from orbit.agent.application.outcomes import (
    Outcome,
    UserStop,
    ended,
    is_waiting,
    run_task_to_end,
)
from orbit.agent.application.ports import (
    ChecksUnreadable,
    CoderTree,
    SpecCopyFailed,
    TreeFailed,
)
from orbit.agent.application.record_moves import RecordMoves
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.role_workspace import RunTask, enter_recheck_binds, place_for
from orbit.agent.application.run_mounts import RunMounts, RunPlace
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.spec_change import (
    CarriedSpec,
    judge_spec_change,
    read_base_spec_copy,
    read_marker_texts,
)
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import Changed, Tasks
from orbit.agent.application.triggers import TriggerEngine
from orbit.agent.application.verifier import Verifier
from orbit.agent.domain.appeals import (
    NO_APPEALS_BOOK,
    NOTHING_LEFT,
    AppealBook,
    TreeChanges,
    is_emptied_by_appeal,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import (
    CONFIG_PATH,
    ConfiguredChecks,
    find_new_warnings,
    is_keeping_checks,
    keep_checks,
    word_checks_kept,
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
from orbit.agent.domain.habitat_waits import (
    HabitatNeed,
    HabitatWait,
    word_asked_work_kept,
    word_waiting_reason,
)
from orbit.agent.domain.merge_holds import (
    Beneath,
    HeldPiece,
    choose_rechecked,
    find_piece_span,
    holding_sets,
)
from orbit.agent.domain.pair_integration import (
    LANDING_CONFLICT,
    LANDING_GONE,
    LANDING_HALTED,
    LANDING_HELD,
    LANDING_REBASING,
    Rebase,
    describe_parked_hold,
    word_parked_work_kept,
    word_rebased_work_kept,
)
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.proofs import (
    ALREADY_FIXED,
    OfferedCommand,
    ProofFailed,
    ProofPrerun,
    ProofsFirst,
    ProofsPassed,
    ProofsUnread,
    ProofUnstarted,
    RoleVerification,
    RunKind,
    RunStart,
    StoredProof,
    choose_run_start,
    classify_prerun,
    find_earliest_commit,
    find_marker_path,
    word_landed_since,
    word_landed_unlisted,
)
from orbit.agent.domain.recipes import choose_held_work_step
from orbit.agent.domain.reviews import LandingReview
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.sessions import SavedParked, SavedWaiting, find_landing_review
from orbit.agent.domain.spec_folder import (
    AddedSpecCommands,
    find_added_commands,
    find_marker_folders,
    word_added_commands,
    word_session_proofs_unread,
    word_spec_unwritten,
)
from orbit.agent.domain.summary_notes import NO_SUMMARY_NOTES, SummaryNotes, find_summary_notes
from orbit.agent.domain.trees import Tree
from orbit.agent.domain.unchecked_work import (
    choose_unchecked_end,
    drop_unchecked,
    is_ended_unchecked_again,
    is_fix_left_unlanded,
    keep_unchecked,
    word_unchecked_again,
    word_unchecked_rerun_prompt,
)
from orbit.agent.domain.usage_limits import FIX_ERROR_NOTE, Outages, RuntimeStop, clears_outage
from orbit.agent.domain.verification import (
    CheckSet,
    FallbackFixes,
    Killed,
    StepFailure,
    fix_prompt,
)
from orbit.execution.cancelling import stop, waited_out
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
from orbit.tracing import AttributeKey, NoSpan, Span, SpanEventName, current_span

RunEnd = Literal[
    "finished",
    "cancelled",
    "limited",
    "api_unavailable",
    "fix_failed",
    "habitat",
    "appeal",
    "unchecked",
]

Seating = Literal["seated", "unneeded", "dropped"]

type HearInterfaceChanges = Callable[[TaskState, tuple[str, ...]], Awaitable[None]]
"""Hears the declared interface changes the agent of the task that ended as the state given
said it made, as its work lands, before the landing's reviews and triggers."""


@dataclass(frozen=True)
class Beside:
    review: ReviewLane | None
    gate: SessionGate
    coders: CoderSeat
    tracing: TaskTracing
    records: RecordMoves
    elsewhere: frozenset[str]
    disabled: frozenset[str]
    outages: Outages
    triggers: TriggerEngine
    sets: SetRuns | None
    holds: MergeHolds | None
    save: Changed
    habitats: HabitatRebuilds | None
    waits: HabitatWaits
    ready: Callable[[str], bool]
    appeals: Appeals
    interfaces: HearInterfaceChanges


type _Landable = SavedWaiting | SavedParked


class _SavedNotes(TypedDict):
    interface_changes: tuple[str, ...]
    concerns: tuple[str, ...]


type RebaseAsk = Literal["unmoved", "deferred", "asked"]


@dataclass(frozen=True)
class _AskedWork:
    """The commits after ``start`` up to ``tip`` of the held work of task ``task_id``, asked
    for its recipe's rebase as a hold's fix lands over it, or, while another task's wait is kept,
    ``deferred``, its piece left out of the landing and waiting for its ask."""

    task_id: str
    start: str
    tip: str
    deferred: SavedWaiting | None = None


@dataclass(frozen=True)
class _ParkedRerun:
    """The ``parked`` work of a task rerunning for its recipe's rebase, brought back onto the
    coder's tree from ``start`` unless ``restored`` is false."""

    parked: SavedParked
    start: str
    restored: bool


class WorkLane:
    """Cancelling :meth:`run` cancels the task running, and the cancel goes on once that task has
    ended; the user's stop, :meth:`stopped_by_user`, cancels only the agent's run, and work it
    finished before the stop still lands. A task's coder's slot is given back however it ends."""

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
        self._habitats = beside.habitats
        self._waits = beside.waits
        self._appeals = beside.appeals
        self._interfaces = beside.interfaces
        self._waiting_in_tree: list[SavedWaiting] = []
        self._parked_by_side: dict[str, SavedParked] = {}
        self._unchecked: tuple[str, ...] = ()
        self._stacked: list[tuple[TaskState, str | None, LandingReview]] = []
        self._tree_lock = asyncio.Lock()
        self._releasing = Background("landing", desk.publish)
        self._rearming = Background("pair landing", desk.publish)
        self._holds_coder_slot = False
        self._merged_commit_by_task: dict[str, str] = {}
        self._fixes_landed: set[str] = set()
        self._summary_notes: dict[str, SummaryNotes] = {}
        self._proven: set[str] = set()
        self._head_at_start: dict[str, str] = {}
        self._fallbacks = FallbackFixes()
        self._running = False
        self._agent = StoppableRun()
        self._current: str | None = None
        self._stopped_at: str | None = None
        self._runtime_stop: RuntimeStop | None = None
        desk.held_pieces = lambda: self.held_pieces
        desk.waiting_tasks = lambda: self.waiting_to_merge

    def reset(
        self,
        waiting: Sequence[SavedWaiting] = (),
        habitat_wait: HabitatWait | None = None,
        parked: Sequence[SavedParked] = (),
        appeals: AppealBook = NO_APPEALS_BOOK,
        unchecked: tuple[str, ...] = (),
    ) -> None:
        """Forget what the session left ran, whose task ids the next one reuses, and take on the
        work the session opened saved; the session left keeps its own work waiting and parked, as
        saved as the switch began."""
        self._waits.restore(habitat_wait)
        self._appeals.restore(appeals)
        self._unchecked = unchecked
        self._fallbacks = FallbackFixes()
        self._stopped_at = None
        self._merged_commit_by_task.clear()
        self._fixes_landed.clear()
        pieces: tuple[_Landable, ...] = (*waiting, *parked)
        self._summary_notes = _read_notes(pieces)
        self._proven.clear()
        self._head_at_start.clear()
        self._waiting_in_tree = list(waiting)
        self._stacked.clear()
        self._parked_by_side = {each.task_id: each for each in parked}

    async def recheck_habitat(self) -> None:
        await self._waits.recheck()

    @property
    def waiting_to_merge(self) -> tuple[str, ...]:
        return tuple(waiting.state.id for waiting in self._waiting_in_tree)

    @property
    def held_tasks(self) -> tuple[str, ...]:
        """The ids of the tasks whose finished work the lane holds, waiting to land."""
        parked = (each.state.id for each in self._parked_by_side.values())
        return (*self.waiting_to_merge, *parked)

    @property
    def waiting(self) -> tuple[SavedWaiting, ...]:
        return tuple(self._waiting_in_tree)

    @property
    def held_pieces(self) -> tuple[HeldPiece, ...]:
        """Each piece of work waiting to merge in the coder's tree, oldest first."""
        return tuple(
            HeldPiece(waiting.count, waiting.subjects) for waiting in self._waiting_in_tree
        )

    @property
    def parked(self) -> tuple[SavedParked, ...]:
        return tuple(self._parked_by_side.values())

    @property
    def habitat_wait(self) -> HabitatWait | None:
        return self._waits.wait

    @property
    def appeals(self) -> AppealBook:
        return self._appeals.book

    @property
    def unchecked(self) -> tuple[str, ...]:
        """The tasks whose finished work Orbit couldn't check, kept to check again, oldest
        first."""
        return self._unchecked

    async def forget_unchecked(self, task_id: str) -> None:
        if task_id in self._unchecked:
            self._unchecked = drop_unchecked(self._unchecked, task_id)
            await self._save()

    def release(self) -> None:
        """Land the work waiting, or while merges are held ask for the rebase of a piece whose
        base recipe moved, and tell the pairs of the work parked again, in the background once no
        task works in the tree; nothing while the session is halted, as lifting the halt calls
        this again."""
        if self._gate.halted():
            return
        if self._waiting_in_tree:
            self._releasing.start(self._land_waiting())
        if self._parked_by_side and self._refuse_parked_landing() is None:
            self._rearming.start(self._note_parked_again())

    async def stop_releasing(self) -> None:
        await self._releasing.stop()
        await self._rearming.stop()

    async def _note_parked_again(self) -> None:
        mail = self._desk.pairs
        for task_id in tuple(self._parked_by_side):
            pairing = await mail.find_pairing(task_id)
            if pairing is not None:
                await mail.note_parked(pairing)

    def stopped_by_user(self) -> bool:
        """Cancel the agent's run of the task going and run no other; returns whether a run was
        going."""
        if not self._running:
            return False
        self._agent.stop()
        self._coders.drop()
        return True

    @property
    def current(self) -> str | None:
        return self._current or self.next_work()

    @property
    def runtime_stop(self) -> RuntimeStop | None:
        return self._runtime_stop

    @property
    def waiting_for_coder(self) -> int | None:
        return self._coders.position

    @property
    def coders_busy(self) -> int | None:
        coders = self._coders
        return None if coders.position is None else coders.busy

    def next_work(self, tried: Collection[str] = ()) -> str | None:
        reviews = self._review.roles if self._review is not None else frozenset()
        exclude = self._elsewhere | reviews | self._disabled | self._find_unready_roles()
        first = self._stopped_at or self._find_waiting_task()
        return self._board.next_runnable(skip=tried, exclude=exclude, first=first)

    def _find_unready_roles(self) -> frozenset[str]:
        ready = self._ready
        return frozenset(t.task.role for t in self._board.tasks if not ready(t.task.role))

    def _find_waiting_task(self) -> str | None:
        wait = self._waits.wait
        if wait is not None:
            return wait.task_id
        return self._appeals.find_rerun_task() or next(iter(self._unchecked), None)

    @property
    def disabled_waiting(self) -> str | None:
        task_id = self._board.next_runnable(roles=self._disabled)
        return None if task_id is None else self._board.get(task_id).task.role

    async def run(self, held: Callable[[str], bool] = lambda _: False) -> RunEnd:
        """Run the tasks waiting, the one the last run stopped at first, until none is left or the
        next is one ``held`` holds back; returns why the run ended. Any other cancel goes on once
        the task running has ended."""
        self._running = True
        self._agent.reset()
        try:
            return await self._run_tasks(current_span(), held)
        finally:
            self._running = False

    async def _run_tasks(self, cause: Span, held: Callable[[str], bool]) -> RunEnd:
        tried: set[str] = set()
        try:
            while (task_id := self.next_work(tried)) is not None:
                stop = self._find_run_stop(task_id, held)
                if stop is not None:
                    return stop
                model = self._model(task_id)
                with self._tracing.task(self._board, task_id, model, (cause,)):
                    end = await self._seat_and_run(task_id, tried)
                if end is not None:
                    return end
            return "finished"
        finally:
            self._unseat()

    def _find_run_stop(self, task_id: str, held: Callable[[str], bool]) -> RunEnd | None:
        if self._gate.halted():
            return "cancelled"
        if self._waits.needs is not None:
            return "habitat"
        return "finished" if held(task_id) else None

    def _model(self, task_id: str) -> str | None:
        return self._board.get(task_id).task.settings.model

    async def _seat_and_run(self, task_id: str, tried: set[str]) -> RunEnd | None:
        seating = await self._seat(task_id, tried)
        if seating != "seated":
            return None if seating == "unneeded" and not self._agent.stopped else "cancelled"
        try:
            return await self._run_seated(task_id, tried)
        finally:
            if task_id in tried:
                self._unseat()

    async def _seat(self, task_id: str, tried: set[str]) -> Seating:
        if not self._takes_slot(task_id):
            self._unseat()
            return "seated"
        return "seated" if self._holds_coder_slot else await self._wait_in_line(self._coders, tried)

    async def _wait_in_line(self, coders: CoderSeat, tried: set[str]) -> Seating:
        watch = asyncio.create_task(self._leave_line_unneeded(coders, tried))
        try:
            self._holds_coder_slot = await self._tracing.seat(coders)
        finally:
            await stop(watch)
        if self._holds_coder_slot:
            return "seated"
        return "dropped" if watch.cancelled() else "unneeded"

    async def _leave_line_unneeded(self, coders: CoderSeat, tried: set[str]) -> None:
        while self._takes_slot(self.next_work(tried)):
            await self._tasks.moved()
        coders.drop()

    def _takes_slot(self, task_id: str | None) -> bool:
        if task_id is None:
            return False
        role = self._desk.agents.roles.get(self._board.get(task_id).task.role)
        return role is not None and role.takes_coder_slot

    def _unseat(self) -> None:
        if self._holds_coder_slot:
            self._holds_coder_slot = False
            self._coders.release()

    async def _run_seated(self, task_id: str, tried: set[str]) -> RunEnd | None:
        if self._review is not None:
            await self._review.reopen_fix(task_id)
        if self._gate.halted() or self.next_work(tried) != task_id:
            return None
        tried.add(task_id)
        self._stopped_at = None
        started = self._board.get(task_id)
        outcome = await self._run_task(task_id)
        return await self._end_at(started, outcome)

    async def _end_at(self, started: TaskState, outcome: Outcome) -> RunEnd | None:
        if outcome.status == "cancelled" or self._agent.stopped:
            return "cancelled"
        waiting = await self._find_wait(started.id, outcome)
        if waiting is not None:
            return waiting
        if outcome.status == "error" and (end := await self._stop_at(started, outcome)):
            self._stopped_at = started.id
            return end
        return None

    async def _wait_for_habitat(self, task_id: str, outcome: Outcome) -> bool:
        if outcome.habitat is not None:
            await self._waits.ask(task_id, outcome.habitat)
            return True
        if outcome.status not in CUT_SHORT_STATUSES:
            await self._waits.settle(task_id)
        return False

    async def _find_wait(self, task_id: str, outcome: Outcome) -> RunEnd | None:
        if outcome.unchecked is not None:
            return await self._keep_unchecked(task_id)
        await self.forget_unchecked(task_id)
        if outcome.appeal is not None:
            return await self._wait_for_appeal(task_id)
        return "habitat" if await self._wait_for_habitat(task_id, outcome) else None

    async def _keep_unchecked(self, task_id: str) -> RunEnd:
        await self._waits.settle(task_id)
        self._unchecked = keep_unchecked(self._unchecked, task_id)
        await self._save()
        return "unchecked"

    async def _wait_for_appeal(self, task_id: str) -> RunEnd | None:
        await self._waits.settle(task_id)
        return "appeal" if self._appeals.find_waiting() is not None else None

    async def _stop_at(self, started: TaskState, error: Outcome) -> RunEnd | None:
        stop = self._failure(started.task.role, error)
        if stop is not None:
            return self._stop_for(stop, error.detail)
        if started.fixes is None or is_ended_unchecked_again(error.status, error.reason):
            return None
        await self._publish(Notice(message=FIX_ERROR_NOTE))
        return "fix_failed"

    def _stop_for(self, stop: RuntimeStop, error: str) -> RunEnd:
        self._runtime_stop = stop
        self._outages.stopped(stop, error)
        return "limited" if stop.failure.kind == "usage_limit" else "api_unavailable"

    async def _run_task(self, task_id: str) -> Outcome:
        self._current = task_id
        try:
            return await self._run_current(task_id)
        finally:
            self._current = None

    async def _run_current(self, task_id: str) -> Outcome:
        run = partial(self._run_started, task_id)
        stop = UserStop(STOPPED_BY_YOU, self._cancel_step)
        state = self._board.get(task_id)
        outcome: Outcome | None = None
        try:
            outcome = await run_task_to_end(self._tasks, task_id, run, stop, self._publish)
            return outcome
        finally:
            await self._report_to_review(state, outcome)

    async def _run_started(self, task_id: str) -> Outcome:
        await self._start(task_id)
        return await self._run_agent(task_id)

    async def _cancel_step(self) -> None:
        await self._verifier.cancel()

    async def _start(self, task_id: str) -> None:
        if self._sets is not None:
            self._sets.release_panel()
        await self._verifier.reset()
        await self._publish(TaskStarted(task_id=task_id))

    async def _report_to_review(self, state: TaskState, outcome: Outcome | None) -> None:
        await self._report_stacked()
        commit = self._merged_commit_by_task.pop(state.id, None)
        fix_landed = state.id in self._fixes_landed
        self._fixes_landed.discard(state.id)
        proven = self._take_proven(state.id)
        if outcome is None or is_waiting(outcome):
            if commit is not None:
                await self._report_landed(state, commit, current_span(), "at_landing")
            return
        ended = state.model_copy(update={"status": outcome.status})
        if proven:
            await self._report_proven(ended)
            return
        await self._report_end(ended, commit, self._failure(state.task.role, outcome))
        if not fix_landed:
            await self._report_unlanded_fix(ended, outcome)

    def _take_proven(self, task_id: str) -> bool:
        proven = task_id in self._proven
        self._proven.discard(task_id)
        return proven

    async def _report_proven(self, state: TaskState) -> None:
        holds = self._holds
        assert holds is not None
        await holds.hear_proven_fix(self._board.list_fixed(state))
        if self._review is not None:
            await self._review.hear_proven(state)
        self._triggers.run(await self._triggers.finished(state))

    async def _report_unlanded_fix(self, state: TaskState, outcome: Outcome) -> None:
        if self._holds is not None and is_fix_left_unlanded(outcome.status, outcome.reason):
            await self._holds.hear_unlanded_fix(state)

    async def _report_end(
        self, state: TaskState, commit: str | None, stop: RuntimeStop | None
    ) -> None:
        if commit is not None:
            await self._report_landed(state, commit, current_span(), "at_landing")
        elif not self._is_held(state.id):
            await self._report_ended(state, stop)
        self._triggers.run(await self._triggers.finished(state))

    async def _report_ended(self, state: TaskState, stop: RuntimeStop | None) -> None:
        self._summary_notes.pop(state.id, None)
        if self._review is not None:
            await self._review.ended(state, stop)

    def _is_held(self, task_id: str) -> bool:
        return task_id in self.held_tasks

    async def _report_landed(
        self, state: TaskState, commit: str, span: Span, reviewed: LandingReview
    ) -> None:
        notes = self._summary_notes.pop(state.id, NO_SUMMARY_NOTES)
        if notes.interface_changes:
            await self._interfaces(state, notes.interface_changes)
        if self._review is not None:
            await self._review.landed(state, commit, span, notes.concerns, reviewed)
        else:
            self._triggers.run(await self._triggers.landed(state, commit))

    async def _run_agent(self, task_id: str) -> Outcome:
        kind = self._find_run_kind(task_id)
        where = self._workspace(task_id)
        try:
            task = await self._find_run_task(task_id)
            keep = kind == "keeping"
            start = choose_run_start(kind, self._find_verification(task_id), task.proofs)
            async with self._guard_workspace(task_id, where) as unrestored:
                if unrestored is not None:
                    return ended("gave_up", gave_up(word_rebased_work_kept(unrestored)))
                async with place_for(where, self._desk, keep, task=task) as place:
                    self._note_start(task_id, place)
                    return await self._end_emptied(task_id, task) or await self._run_prepared(
                        task_id, place, start
                    )
        finally:
            self._head_at_start.pop(task_id, None)

    @asynccontextmanager
    async def _guard_workspace(self, task_id: str, where: Workspace) -> AsyncIterator[str | None]:
        """Yield the ref of task ``task_id``'s parked work it reruns for its recipe's rebase
        when that work couldn't be brought back onto the coder's tree, none otherwise. Work
        brought back that the run doesn't park again is parked again on the way out."""
        if where != "worktree":
            yield None
            return
        async with self._tree_lock:
            rerun = await self._restore_rebased(task_id)
            try:
                with self._waits.arm_tree(task_id):
                    yield None if rerun is None or rerun.restored else rerun.parked.ref
            finally:
                await waited_out(self._take_rerun_off(rerun))

    async def _restore_rebased(self, task_id: str) -> _ParkedRerun | None:
        parked = self._find_parked_rerun(task_id)
        if parked is None:
            return None
        tree = self._desk.agents.tree
        assert tree is not None
        before = await tree.head()
        return _ParkedRerun(parked, before, await self._restore_commits(parked))

    def _find_parked_rerun(self, task_id: str) -> SavedParked | None:
        if not self._has_wait(task_id):
            return None
        return next(
            (each for each in self._parked_by_side.values() if each.state.id == task_id), None
        )

    async def _take_rerun_off(self, rerun: _ParkedRerun | None) -> None:
        if rerun is None or not rerun.restored:
            return
        parked = rerun.parked
        if self._parked_by_side.get(parked.task_id) != parked:
            return
        tree = self._desk.agents.tree
        assert tree is not None
        await self._take_off(tree, parked.model_copy(update={"start": rerun.start}))

    def _find_run_kind(self, task_id: str) -> RunKind:
        fixing = self._board.get(task_id).fixes is not None
        keeping = (
            fixing
            or self._has_wait(task_id)
            or self._appeals.has_appeal(task_id)
            or task_id in self._unchecked
        )
        return "keeping" if keeping else "fresh"

    def _find_verification(self, task_id: str) -> RoleVerification:
        return "verified" if self._is_verified(task_id) else "unverified"

    async def _find_run_task(self, task_id: str) -> RunTask:
        return await self._collect_run_task((self._board.get(task_id),))

    async def _collect_run_task(self, states: Sequence[TaskState]) -> RunTask:
        last = states[-1]
        contract = await self._desk.pairs.find_contract(last.id)
        proofs = await self._collect_proofs(states)
        return RunTask(last.task.role, contract, proofs, self._collect_agreed(states))

    def _collect_agreed(self, states: Sequence[TaskState]) -> dict[str, str | None]:
        return self._appeals.collect_agreed([state.id for state in states])

    async def _collect_proofs(self, states: Sequence[TaskState]) -> tuple[StoredProof, ...]:
        return tuple(
            [
                proof
                for state in states
                for proof in await self._desk.collect_carried_proofs(state.id)
            ]
        )

    def _has_wait(self, task_id: str) -> bool:
        return self._waits.has_wait(task_id)

    async def _run_prepared(self, task_id: str, place: RunPlace, start: RunStart) -> Outcome:
        root = place.root
        unready = await self._end_unready_fix(task_id)
        if unready is not None:
            return unready
        proven = await self._end_proven(task_id, place, start)
        if proven is not None:
            return proven
        await self._records.move(task_id, root)
        await self._waits.prepare_rerun(task_id, root)
        task = self._board.get(task_id).task
        verifier = self._verifier
        before = await verifier.state_before(task, root)
        with self._tracing.run() as run:
            fixing = self._fallbacks.find_target(task_id)
            agent = AgentRun(task_id, self._tasks, verifier, self._desk, fixing)
            rerun = self._waits.rerun_prompt(task_id, task.prompt) or self._recheck_prompt(
                task_id, task.prompt
            )
            agent.replace_prompt(self._appeals.add_brief(task_id, rerun))
            outcome = await self._agent.run_alone(agent.run(before, root, run, place=place))
            self._heard_from(task.role, outcome)
            return await self._settle(task_id, outcome, place, before)

    def _recheck_prompt(self, task_id: str, prompt: str) -> str:
        return word_unchecked_rerun_prompt(prompt) if task_id in self._unchecked else prompt

    async def _end_emptied(self, task_id: str, task: RunTask) -> Outcome | None:
        tree = self._desk.agents.tree
        if tree is None or not self._appeals.has_removal(task_id):
            return None
        changes: TreeChanges = "changed" if await tree.has_changes() else "unchanged"
        appeals = self._appeals.book.appeals
        if not is_emptied_by_appeal(appeals, task_id, task.proofs, task.agreed, changes):
            return None
        return Outcome("completed", reason=NOTHING_LEFT)

    async def _end_proven(self, task_id: str, place: RunPlace, start: RunStart) -> Outcome | None:
        tree = self._desk.agents.tree
        if not isinstance(start, ProofsFirst) or tree is None or self._holds is None:
            return None
        image = await self._verifier.images.choose_work_check_image(place.root, place.binds)
        trying = self._verifier.try_proofs(task_id, start.proofs, place.root, image)
        prerun = classify_prerun(await self._agent.run_alone(trying))
        return await self._take_prerun(task_id, tree, start.proofs, prerun)

    async def _take_prerun(
        self, task_id: str, tree: CoderTree, proofs: Sequence[StoredProof], prerun: ProofPrerun
    ) -> Outcome | None:
        match prerun:
            case ProofsPassed():
                return await self._close_proven(task_id, tree, find_earliest_commit(proofs))
            case ProofUnstarted(step=step, reason=reason):
                current_span().event(
                    SpanEventName.PROOF_UNRUN,
                    {AttributeKey.PROOF_STEP: step, AttributeKey.ERROR_MESSAGE: reason},
                )
                return None
            case ProofFailed():
                return None
            case unexpected:
                assert_never(unexpected)

    async def _close_proven(self, task_id: str, tree: CoderTree, commit: str) -> Outcome:
        detail = await _word_landed(tree, commit)
        self._proven.add(task_id)
        return Outcome("completed", reason=ALREADY_FIXED, detail=detail)

    def _heard_from(self, role: str, outcome: Outcome) -> None:
        runtime = self._desk.agents.runtime(role)
        if runtime is not None and clears_outage(self._failure(role, outcome)):
            self._outages.heard_from(runtime)

    def _failure(self, role: str, outcome: Outcome) -> RuntimeStop | None:
        return runtime_stop(self._desk.agents, role, outcome)

    async def _settle(
        self, task_id: str, outcome: Outcome, place: RunPlace, before: Tree
    ) -> Outcome:
        verifier = self._verifier
        if outcome.unchecked is not None:
            return self._end_unchecked(task_id, outcome.unchecked, outcome)
        if outcome.status == "completed":
            outcome = await self._land(task_id, outcome, place)
        if outcome.failure is not None and outcome.status == "unverified":
            await self._queue_fix(verifier, task_id, outcome.failure, before)
        return outcome

    def _end_unchecked(self, task_id: str, failure: str, outcome: Outcome) -> Outcome:
        if choose_unchecked_end(self._unchecked, task_id) == "kept":
            return outcome
        reason, detail = word_unchecked_again(failure)
        return replace(outcome, status="error", reason=reason, detail=detail, unchecked=None)

    async def _use_checks(self, checks: ConfiguredChecks, tree: CoderTree) -> None:
        self._desk.use_checks(checks)
        tree.use_setup(checks.setup)
        await self._use_sets(checks.sets)
        await self._verifier.use_steps()

    async def _use_sets(self, sets: tuple[CheckSet, ...]) -> None:
        if self._sets is not None:
            self._sets.use_sets(sets)
        if self._holds is not None:
            await self._holds.use_sets(holding_sets(sets))

    async def _land(self, task_id: str, outcome: Outcome, place: RunPlace) -> Outcome:
        home = self._find_landing_home(task_id)
        if home is None:
            return outcome
        moved = await self._find_recipe_moved(task_id, place.root)
        if moved is not None:
            return moved
        state = self._board.get(task_id)
        tree, mounts = home
        unput = await self._put_spec_copy(tree, mounts, state, place.root)
        if unput is not None:
            return unput
        return await self._commit_landing(tree, state, outcome, place)

    async def _find_recipe_moved(self, task_id: str, root: str) -> Outcome | None:
        habitats = self._habitats
        need = None if habitats is None else await habitats.find_recipe_moved(task_id, root)
        if need is None:
            return None
        reason, detail = word_waiting_reason(need)
        return Outcome("pending", reason=reason, detail=detail, habitat=need)

    def _find_landing_home(self, task_id: str) -> tuple[CoderTree, RunMounts] | None:
        tree, mounts = self._desk.agents.tree, self._desk.agents.mounts
        if tree is None or mounts is None or self._workspace(task_id) != "worktree":
            return None
        return tree, mounts

    async def _commit_landing(
        self, tree: CoderTree, state: TaskState, outcome: Outcome, place: RunPlace
    ) -> Outcome:
        message = _message(state, outcome)
        self._note_summaries(state.id, outcome.summaries)
        pairing = await self._desk.pairs.find_pairing(state.id)
        if pairing is not None:
            await self._hold_for_pair(state, message, pairing)
            return outcome
        if self._held_back(state) or await self._wait_for_rebase_unheld(place.root):
            await self._commit_waiting(state, message)
            return outcome
        asked = await self._ask_for_rebase_beneath_fix(tree, place.root)
        try:
            landing = await self._land_reloading_checks(
                tree, lambda: self._merge(state, message, place.root, self._list_beneath(asked))
            )
        finally:
            await waited_out(self._put_back_asked(tree, asked))
        if landing.failure is not None:
            return _fail_rebased(landing.failure)
        self._landed_fix(state, landing)
        return outcome

    def _note_summaries(self, task_id: str, summaries: Sequence[str]) -> None:
        notes = find_summary_notes(summaries)
        if notes == NO_SUMMARY_NOTES:
            self._summary_notes.pop(task_id, None)
        else:
            self._summary_notes[task_id] = notes

    def _save_notes(self, task_id: str) -> _SavedNotes:
        notes = self._summary_notes.get(task_id, NO_SUMMARY_NOTES)
        return {"interface_changes": notes.interface_changes, "concerns": notes.concerns}

    async def _put_spec_copy(
        self, tree: CoderTree, mounts: RunMounts, state: TaskState, root: str
    ) -> Outcome | None:
        proofs = await self._collect_proofs((state,))
        agreed = self._appeals.collect_agreed((state.id,))
        if not proofs and not agreed:
            return None
        session = await self._list_session_commands() if proofs else ()
        if isinstance(session, ProofsUnread):
            return Outcome("unverified", reason=session.reason, detail=session.reason)
        return await self._write_spec_copy(tree, mounts, root, CarriedSpec(proofs, session, agreed))

    async def _write_spec_copy(
        self,
        tree: CoderTree,
        mounts: RunMounts,
        root: str,
        carried: CarriedSpec,
    ) -> Outcome | None:
        head = await tree.head()
        copy = await read_base_spec_copy(tree, self._desk.agents.spec_folder, head, carried)
        try:
            await mounts.put_spec_files(root, copy.folder, copy.files)
        except SpecCopyFailed as exc:
            reason = word_spec_unwritten(str(exc))
            current_span().error(reason, exc)
            return Outcome("unverified", reason=reason, detail=reason)
        return None

    async def _list_session_commands(self) -> Sequence[OfferedCommand] | ProofsUnread:
        return await read_session_proofs(self._desk.session_commands, word_session_proofs_unread)

    async def _land_proofs(self, states: Sequence[TaskState]) -> None:
        proofs = await self._collect_proofs(states) if states else ()
        confirmed = tuple(stored for stored in proofs if stored.proof.state == "confirmed")
        if confirmed:
            await self._desk.land_proofs(confirmed)

    @asynccontextmanager
    async def _enter_recheck_binds(
        self, states: Sequence[TaskState], checkout: str, beneath: Beneath
    ) -> AsyncIterator[RecheckHold]:
        task = await self._collect_run_task(choose_rechecked(states, beneath))
        async with enter_recheck_binds(self._desk, task, checkout) as binds:
            yield RecheckHold(binds, task.proofs)

    def _refuse_changes(self, states: Sequence[TaskState]) -> LandingRefusals:
        return LandingRefusals(
            partial(self._refuse_landing, states),
            self._desk.agents.spec_folder,
            "unguarded" if self._habitats is None else "guarded",
        )

    async def _refuse_landing(self, states: Sequence[TaskState], change: LandingRead) -> str | None:
        habitats, task_ids = self._habitats, [state.id for state in states]
        habitat = None if habitats is None else await habitats.refuse_changes(change, task_ids)
        if habitat is not None:
            return habitat
        spec = change.spec
        proofs = await self._collect_proofs(states) if spec.work else ()
        agreed = self._collect_agreed(states)
        return await judge_spec_change(
            spec, self._desk.agents.spec_folder, proofs, self._list_session_commands, agreed
        )

    async def _land_reloading_checks(
        self, tree: CoderTree, land: Callable[[], Awaitable[Landing]]
    ) -> Landing:
        before = await tree.base_commit()
        habitat_base = await self._read_habitat_base()
        landing = await land()
        await self._take_landed_recipe()
        moved = await self._find_base_move(tree, before)
        await self._reload_checks(tree, moved)
        await self._note_spec_commands_added(tree, moved)
        await self._check_habitat(habitat_base)
        return landing

    async def _read_habitat_base(self) -> str | None:
        return None if self._habitats is None else await self._habitats.read_base()

    async def _take_landed_recipe(self) -> None:
        if self._habitats is not None:
            await self._habitats.take_landed_recipe()

    async def _check_habitat(self, before: str | None) -> None:
        if self._habitats is not None:
            await self._habitats.check(before)

    async def _reload_checks(self, tree: CoderTree, moved: BaseMove | None) -> None:
        changed = moved is not None and CONFIG_PATH in moved.changed
        span = current_span()
        span.set_attributes({AttributeKey.CHECKS_CONFIG_CHANGED: changed})
        if not changed:
            return
        read = self._desk.agents.read_checks
        try:
            checks = await asyncio.to_thread(read, self._desk.agents.root)
        except ChecksUnreadable as exc:
            span.set_attributes({AttributeKey.CHECKS_RELOADED: False})
            await self._publish(ErrorOccurred(code=INVALID, message=word_unreadable(str(exc))))
            return
        await waited_out(self._take_checks(checks, tree, span))

    async def _find_base_move(self, tree: CoderTree, before: str) -> BaseMove | None:
        try:
            after = await tree.base_commit()
            if after == before:
                return None
            return BaseMove(before, after, tuple(await tree.changed_files(before, after)))
        except TreeFailed as exc:
            message = word_unchecked(str(exc))
            current_span().error(message, exc)
            await self._publish(ErrorOccurred(code=GIT_FAILED, message=message))
            return None

    async def _note_spec_commands_added(self, tree: CoderTree, moved: BaseMove | None) -> None:
        if moved is None:
            return
        folders = find_marker_folders(moved.changed, self._desk.agents.spec_folder)
        added = await self._read_added_commands(tree, moved, folders) if folders else None
        if added is not None:
            await self._publish(Notice(message=word_added_commands(added)))

    async def _read_added_commands(
        self, tree: CoderTree, moved: BaseMove, folders: Sequence[str]
    ) -> AddedSpecCommands | None:
        try:
            before = await read_marker_texts(tree, folders, moved.before)
            after = await read_marker_texts(tree, folders, moved.after)
        except TreeFailed as exc:
            current_span().error(str(exc), exc)
            return None
        return find_added_commands([find_marker_path(folder) for folder in folders], before, after)

    async def _take_checks(self, checks: ConfiguredChecks, tree: CoderTree, span: Span) -> None:
        in_use = self._desk.agents.checks
        if is_keeping_checks(in_use, checks):
            await self._keep_checks(in_use, checks, span)
            return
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
        for warning in find_new_warnings(in_use, checks):
            await self._publish(Notice(message=warning))

    async def _keep_checks(
        self, in_use: ConfiguredChecks, checks: ConfiguredChecks, span: Span
    ) -> None:
        span.set_attributes(
            {
                AttributeKey.CHECKS_RELOADED: False,
                AttributeKey.CHECKS_TASK_CHECKS: len(in_use.task_checks),
            }
        )
        self._desk.use_checks(keep_checks(in_use, checks))
        await self._publish(ErrorOccurred(code=INVALID, message=word_checks_kept(checks.skipped)))

    def _held_back(self, state: TaskState) -> bool:
        holds = self._holds
        return holds is not None and holds.held and not holds.is_fix(state)

    def _landed_fix(self, state: TaskState, landing: Landing) -> None:
        holds = self._holds
        if holds is None or landing.result != "merged":
            return
        fixed = holds.fix_of(state)
        if fixed is not None:
            self._fixes_landed.add(state.id)
            holds.fix_landed(fixed, state.origin)

    def _is_verified(self, task_id: str) -> bool:
        return self._recheck(self._board.get(task_id)) is not None

    def _recheck(self, state: TaskState) -> Verifier | None:
        role = self._desk.agents.roles.get(state.task.role)
        verified = role is not None and role.verify and self._board.find(state.id) is not None
        return self._verifier if verified else None

    def _build_rechecks(self, state: TaskState, landed: Sequence[TaskState]) -> Rechecks:
        enter_binds = partial(self._enter_recheck_binds, landed)
        return Rechecks(self._recheck(state), enter_binds, self._move_start)

    def _move_start(self, task_id: str, commit: str) -> None:
        self._head_at_start[task_id] = commit

    async def _commit_waiting(self, state: TaskState, message: str) -> None:
        tree, holds = self._desk.agents.tree, self._holds
        assert tree is not None and holds is not None
        await tree.commit(message)
        made = await tree.list_commits(self._head_at_start[state.id], await tree.head())
        if made:
            done = state.model_copy(update={"status": "completed"})
            subjects = tuple(commit.subject for commit in made)
            piece = SavedWaiting(
                state=done,
                count=len(made),
                subjects=subjects,
                **self._save_notes(state.id),
            )
            self._waiting_in_tree.append(piece)
            await self._waiting_changed()
            await waited_out(self._book_held_review(piece, made[-1].id))

    async def _book_held_review(self, piece: SavedWaiting, commit: str) -> None:
        if self._review is None:
            return
        record_booked = partial(self._record_booked, piece, commit)
        await self._review.book_held(piece.state, commit, piece.concerns, record_booked)

    def _record_booked(self, piece: SavedWaiting, commit: str) -> None:
        booked = piece.model_copy(update={"reviewed": "booked", "booked_at": commit})
        self._waiting_in_tree = [
            booked if each == piece else each for each in self._waiting_in_tree
        ]

    def _list_beneath(self, asked: _AskedWork | None) -> tuple[SavedWaiting, ...]:
        deferred = None if asked is None else asked.deferred
        return tuple(waiting for waiting in self._waiting_in_tree if waiting != deferred)

    async def _merge(
        self, state: TaskState, message: str, root: str, beneath: Sequence[SavedWaiting]
    ) -> Landing:
        tree = self._desk.agents.tree
        assert tree is not None
        task_id = state.id
        landed = (*(waiting.state for waiting in beneath), state)
        lander = Lander(
            tree,
            self._build_rechecks(state, landed),
            self._publish_noting,
            self._refuse_changes(landed),
        )
        stacked = [_describe_stacked(waiting) for waiting in beneath]
        try:
            return await lander.land(task_id, message, root, self._head_at_start[task_id], stacked)
        finally:
            if lander.merged is not None:
                self._merged_commit_by_task[task_id] = lander.merged
            self._take_stacked(beneath, lander.stacked)
            merged = (state,) if lander.merged is not None else ()
            await waited_out(self._land_proofs((*_find_merged(beneath, lander.stacked), *merged)))

    def _take_stacked(self, beneath: Sequence[_Landable], stacked: Sequence[str | None]) -> None:
        if not stacked:
            return
        self._stacked += [
            (w.state, c, _find_reviewed(w)) for w, c in zip(beneath, stacked, strict=True)
        ]
        self._waiting_in_tree = [
            waiting for waiting in self._waiting_in_tree if waiting not in beneath
        ]

    async def _report_stacked(self) -> None:
        stacked, self._stacked = self._stacked, []
        for state, commit, reviewed in stacked:
            if commit is None:
                await self._report_unlanded(state)
            else:
                await self._report_landed(state, commit, NoSpan("none"), reviewed)
        if stacked:
            await self._waiting_changed()

    async def _waiting_changed(self) -> None:
        holds = self._holds
        assert holds is not None
        holds.changed()
        await self._save()

    async def _land_waiting(self) -> None:
        tree = self._desk.agents.tree
        assert tree is not None
        async with self._tree_lock:
            if self._is_holding():
                await self._ask_for_rebase_held(tree)
                return
            waiting = tuple(self._waiting_in_tree)
            if not self._landable(waiting) or await self._wait_for_rebase(await tree.prepare(True)):
                return
            landing = await self._land_stacked(waiting)
            await self._report_stacked()
            await self._report_unmerged(waiting, landing)

    def _landable(self, waiting: Sequence[SavedWaiting]) -> bool:
        holds = self._holds
        held = holds is not None and (holds.held or not holds.is_known)
        rebasing = choose_held_work_step(self._waits.wait) == "wait"
        return bool(waiting) and not held and not rebasing and not self._gate.halted()

    def _is_holding(self) -> bool:
        holds = self._holds
        return holds is not None and holds.held

    async def _ask_for_rebase_held(self, tree: CoderTree) -> None:
        if self._can_ask_for_rebase():
            await self._ask_for_rebase_beneath(await tree.prepare(True))

    async def _wait_for_rebase_unheld(self, root: str) -> bool:
        return not self._is_holding() and await self._wait_for_rebase(root)

    async def _wait_for_rebase(self, root: str) -> bool:
        return await self._ask_for_rebase_beneath(root) != "unmoved"

    async def _ask_for_rebase_beneath(self, root: str) -> RebaseAsk:
        moved = await self._find_held_recipe_moved(root)
        if moved is None:
            return "unmoved"
        if not self._can_ask_for_rebase():
            return "deferred"
        await self._ask_for_held_rebase(*moved)
        return "asked"

    async def _ask_for_rebase_beneath_fix(self, tree: CoderTree, root: str) -> _AskedWork | None:
        moved = await self._find_held_recipe_moved(root) if self._is_holding() else None
        if moved is None:
            return None
        piece, need = moved
        asked = await self._find_asked_work(tree, piece)
        if not self._can_ask_for_rebase():
            return None if asked is None else replace(asked, deferred=piece)
        await self._ask_for_held_rebase(piece, need)
        return asked

    async def _find_asked_work(self, tree: CoderTree, piece: SavedWaiting) -> _AskedWork | None:
        base = await tree.base_commit()
        commits = await tree.list_commits(base, await tree.head())
        span = find_piece_span(commits, base, self.held_pieces, self._waiting_in_tree.index(piece))
        return None if span is None else _AskedWork(piece.state.id, *span)

    async def _ask_for_held_rebase(self, piece: SavedWaiting, need: HabitatNeed) -> None:
        await self._finish_for_rebase(piece.state.id, need)
        self._summary_notes.pop(piece.state.id, None)
        self._waiting_in_tree = [each for each in self._waiting_in_tree if each != piece]
        await self._waiting_changed()
        await self._waits.ask(piece.state.id, need)

    async def _put_back_asked(self, tree: CoderTree, asked: _AskedWork | None) -> None:
        if asked is None:
            return
        commits = await tree.list_commits(await tree.base_commit(), await tree.head())
        if any(commit.id == asked.tip for commit in commits):
            return
        if await tree.restore_aside(asked.start, asked.tip) == "refused":
            await self._publish(Notice(message=word_asked_work_kept(asked.task_id, asked.tip)))

    def _can_ask_for_rebase(self) -> bool:
        return choose_held_work_step(self._waits.wait) == "land_or_rebase"

    async def _finish_for_rebase(self, task_id: str, need: HabitatNeed) -> None:
        reason, detail = word_waiting_reason(need)
        await self._tasks.finish(task_id, "pending", reason, detail)

    async def _find_held_recipe_moved(self, root: str) -> tuple[SavedWaiting, HabitatNeed] | None:
        habitats, waiting = self._habitats, tuple(self._waiting_in_tree)
        if habitats is None:
            return None
        moved = await habitats.find_first_recipe_moved([each.state.id for each in waiting], root)
        if moved is None:
            return None
        task_id, need = moved
        return next((each, need) for each in waiting if each.state.id == task_id)

    async def _land_stacked(self, waiting: Sequence[_Landable]) -> Landing:
        tree = self._desk.agents.tree
        assert tree is not None
        return await self._land_reloading_checks(tree, lambda: self._merge_stacked(tree, waiting))

    async def _merge_stacked(self, tree: CoderTree, waiting: Sequence[_Landable]) -> Landing:
        last = waiting[-1].state
        states = tuple(each.state for each in waiting)
        lander = Lander(
            tree,
            self._build_rechecks(last, states),
            self._publish_noting,
            self._refuse_changes(states),
        )
        stacked = [_describe_stacked(each) for each in waiting]
        try:
            return await lander.land_stacked(await tree.prepare(True), stacked)
        finally:
            self._take_stacked(waiting, lander.stacked)
            await waited_out(self._land_proofs(_find_merged(waiting, lander.stacked)))

    async def _report_unmerged(self, waiting: Sequence[SavedWaiting], landing: Landing) -> None:
        if landing.result == "merged":
            return
        result, detail = _unmerged(landing)
        for each in waiting:
            merge = TaskMerged(task_id=each.state.id, result=result, detail=detail)
            await self._publish_noting(merge)
        self._waiting_in_tree = [each for each in self._waiting_in_tree if each not in waiting]
        for each in waiting:
            await self._report_unlanded(each.state)
        await self._waiting_changed()

    async def _publish_noting(self, merge: TaskMerged) -> None:
        await self._publish(merge)
        await self._tasks.note_merge(merge)

    async def _report_unlanded(self, state: TaskState) -> None:
        self._summary_notes.pop(state.id, None)
        if self._review is not None:
            await self._review.ended(state)

    def _workspace(self, task_id: str) -> Workspace:
        role = self._desk.agents.roles.get(self._board.get(task_id).task.role)
        return "worktree" if role is None else role.workspace

    def _note_start(self, task_id: str, place: RunPlace) -> None:
        if place.start is not None and self._workspace(task_id) == "worktree":
            self._head_at_start[task_id] = place.start

    async def _end_unready_fix(self, task_id: str) -> Outcome | None:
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
        fixes = self._board.get(task_id).fixes
        if fixes is None:
            return None
        escalated = await self._desk.pairs.find_escalated(task_id)
        if escalated is None:
            return None
        await self._publish(Notice(message=word_fix_withheld(fixes, escalated)))
        return ended("gave_up", gave_up(ESCALATED_REASON))

    async def _holds_fixed_work(self, task_id: str) -> bool:
        tree = self._desk.agents.tree
        fixes = self._board.get(task_id).fixes
        if tree is None or fixes is None:
            return True
        chain = [self._board.get(fixed) for fixed in self._board.list_fixed(self._board.get(fixes))]
        return await tree.has_changes() or await _has_commit(tree, chain)

    async def _hold_for_pair(self, state: TaskState, message: str, pairing: Pairing) -> None:
        tree = self._desk.agents.tree
        assert tree is not None
        await tree.commit(message)
        done = state.model_copy(update={"status": "completed"})
        parked = SavedParked(
            task_id=pairing.task.task_id,
            pair_id=pairing.pair.id,
            state=done,
            start=self._head_at_start[state.id],
            tip="",
            base="",
            **self._save_notes(state.id),
        )
        await self._take_off(tree, parked)
        await self._desk.pairs.note_parked(pairing)

    async def _take_off(self, tree: CoderTree, parked: SavedParked) -> None:
        tip = await tree.head()
        made = await tree.list_commits(parked.start, tip)
        ref = (await tree.set_aside(parked.start, tip)).ref if made else ""
        subjects = tuple(commit.subject for commit in made)
        base = await tree.base_commit()
        self._parked_by_side[parked.task_id] = parked.model_copy(
            update={"tip": tip, "base": base, "subjects": subjects, "ref": ref}
        )
        await self._save_parked()

    async def _save_parked(self) -> None:
        holds = self._holds
        assert holds is not None
        holds.changed()
        await self._save()

    async def _restore_parked(self, task_id: str) -> str | None:
        pairing = await self._desk.pairs.find_pairing(task_id)
        if pairing is None or self._board.get(task_id).fixes is None:
            return None
        paired = pairing.task.task_id
        parked = self._parked_by_side.get(paired)
        if parked is None:
            return None
        tree = self._desk.agents.tree
        assert tree is not None
        self._fallbacks.record_pair_fix(task_id, await tree.head())
        if not await self._restore_commits(parked):
            return parked.ref
        del self._parked_by_side[paired]
        await self._save_parked()
        return None

    async def _restore_commits(self, parked: SavedParked) -> bool:
        tree = self._desk.agents.tree
        assert tree is not None
        if not parked.subjects:
            return True
        return await tree.restore_aside(parked.start, parked.tip) != "refused"

    async def _replay_parked(self, parked: SavedParked) -> bool:
        tree = self._desk.agents.tree
        assert tree is not None
        if not parked.subjects:
            return True
        return await tree.replay_aside(parked.start, parked.tip) == "replayed"

    def find_work_start(self, task_id: str) -> str | None:
        """The commit task ``task_id``'s own work starts on: the one Orbit vouched for in the coder
        tree as its run there started, the tip of any work waiting to merge or else the base's,
        or where its landing last rebased or replayed its work; none while it isn't running
        there."""
        return self._head_at_start.get(task_id)

    def is_parked(self, task_id: str) -> bool:
        return task_id in self._parked_by_side

    def find_parked_tip(self, task_id: str) -> str | None:
        parked = self._parked_by_side.get(task_id)
        return None if parked is None else parked.tip

    @property
    def parked_holds(self) -> tuple[MergeHold, ...]:
        return tuple(
            describe_parked_hold(each.pair_id, each.tip) for each in self._parked_by_side.values()
        )

    async def rebase_parked(self, task_id: str) -> Rebase:
        """Move the work parked for the paired task ``task_id`` onto the base, if the base moved
        since it parked, and park it again there, once no task works in the tree."""
        async with self._tree_lock:
            tree = self._desk.agents.tree
            assert tree is not None
            parked = self._parked_by_side.get(task_id)
            if parked is None or await tree.base_commit() == parked.base:
                return "unmoved"
            await tree.prepare(True)
            before = await tree.head()
            if not await self._replay_parked(parked):
                return "conflict"
            await self._take_off(tree, parked.model_copy(update={"start": before}))
            return "rebased"

    async def land_parked(self, task_id: str) -> str | None:
        """Land the work parked for the paired task ``task_id`` once no task works in the tree;
        returns why it didn't, none once it did. Work that doesn't merge is parked again, but for
        work whose changes are refused, which is set aside. Work carrying a recipe proven over a
        base recipe that moved since is parked again too, its task waiting for the forge smith."""
        async with self._tree_lock:
            if task_id not in self._parked_by_side:
                return LANDING_GONE
            refusal = self._refuse_parked_landing()
            if refusal is not None:
                return refusal
            return await self._land_parked(task_id)

    def _refuse_parked_landing(self) -> str | None:
        if self._gate.halted():
            return LANDING_HALTED
        holds = self._holds
        if holds is not None and (holds.held or not holds.is_known):
            return LANDING_HELD
        return None

    async def _land_parked(self, task_id: str) -> str | None:
        tree = self._desk.agents.tree
        assert tree is not None
        parked = self._parked_by_side[task_id]
        root = await tree.prepare(True)
        before = await tree.head()
        if not await self._replay_parked(parked):
            return LANDING_CONFLICT
        reparked = parked.model_copy(update={"start": before})
        need = await self._find_parked_recipe_moved(parked, root)
        if need is not None:
            return await self._hold_for_rebase(tree, reparked, need)
        return await self._land_replayed(tree, parked, reparked)

    async def _land_replayed(
        self, tree: CoderTree, parked: SavedParked, reparked: SavedParked
    ) -> str | None:
        task_id = parked.task_id
        del self._parked_by_side[task_id]
        try:
            landing = await self._land_stacked([parked])
        except BaseException:
            self._parked_by_side[task_id] = parked
            raise
        await self._report_stacked()
        merged = landing.result == "merged"
        if merged or isinstance(landing.failure, Refusal):
            await self._save_parked()
        else:
            await self._take_off(tree, reparked)
        return None if merged else _unmerged(landing)[1]

    async def _find_parked_recipe_moved(self, parked: SavedParked, root: str) -> HabitatNeed | None:
        habitats = self._habitats
        return None if habitats is None else await habitats.find_recipe_moved(parked.state.id, root)

    async def _hold_for_rebase(
        self, tree: CoderTree, parked: SavedParked, need: HabitatNeed
    ) -> str:
        await self._take_off(tree, parked)
        if self._can_ask_for_rebase():
            await self._finish_for_rebase(parked.state.id, need)
            await self._waits.ask(parked.state.id, need)
        return LANDING_REBASING

    async def queue_pair_fix(self, task_id: str, prompt: str) -> None:
        parked = self._parked_by_side[task_id]
        failed = parked.state
        fix = TaskSpec(prompt=prompt, settings=failed.task.settings, skills=failed.task.skills)
        await self._tasks.change(lambda board: self._add_fix(board, fix, failed.id))

    def _add_fix(self, board: TaskBoard, fix: TaskSpec, fixes: str) -> str:
        fix_id = board.add(fix, fixes=fixes)
        if self._review is not None:
            self._review.joined(fix_id)
        return fix_id

    async def _queue_fix(
        self, verifier: Verifier, task_id: str, failure: StepFailure, before: Tree
    ) -> None:
        escalated = await self._desk.pairs.find_escalated(task_id)
        if escalated is not None:
            await self._publish(Notice(message=word_fix_withheld(task_id, escalated)))
            return
        step = failure.step
        limit = verifier.verification.fallback_fixes
        if self._fallbacks.exhausted(task_id, step.name, limit):
            message = f"Verification step {step.name!r} still fails after {limit} fix attempts."
            await self._publish(ErrorOccurred(code=CHECKS_EXHAUSTED, message=message))
            return
        failed = self._board.get(task_id)
        fix = TaskSpec(
            prompt=fix_prompt(step, failure.reason),
            settings=failed.task.settings,
            skills=failed.task.skills,
        )

        def add(board: TaskBoard) -> None:
            fix_id = self._add_fix(board, fix, task_id)
            self._fallbacks.record(fix_id, task_id, step.name, before, failed.fixes)

        await self._tasks.change(add)


@dataclass(frozen=True)
class BaseMove:
    """The base moving from ``before`` to ``after`` as work landed, changing the paths
    ``changed``."""

    before: str
    after: str
    changed: tuple[str, ...]


def _find_merged(
    pieces: Sequence[_Landable], stacked: Sequence[str | None]
) -> tuple[TaskState, ...]:
    return tuple(
        piece.state for piece, commit in zip(pieces, stacked, strict=False) if commit is not None
    )


def _read_notes(pieces: Sequence[_Landable]) -> dict[str, SummaryNotes]:
    return {
        piece.state.id: notes
        for piece in pieces
        if (notes := SummaryNotes(piece.interface_changes, piece.concerns)) != NO_SUMMARY_NOTES
    }


def _find_reviewed(work: _Landable) -> LandingReview:
    return find_landing_review(work) if isinstance(work, SavedWaiting) else "at_landing"


def _describe_stacked(work: _Landable) -> Stacked:
    count = work.count if isinstance(work, SavedWaiting) else len(work.subjects)
    return work.state.id, HeldPiece(count, work.subjects)


def _unmerged(landing: Landing) -> tuple[MergeResult, str]:
    if landing.failure is None:
        assert landing.result is not None
        return landing.result, landing.detail
    if isinstance(landing.failure, Refusal):
        return "blocked", landing.failure.reason
    return "rebased", _fail_rebased(landing.failure).reason


def _fail_rebased(failure: StepFailure | Killed | Refusal | RecheckUnmade) -> Outcome:
    if isinstance(failure, Refusal | RecheckUnmade):
        return Outcome("unverified", reason=failure.reason, detail=failure.reason)
    ending = end_unverified(failure, "after_rebase")
    return Outcome("unverified", ending.carries, reason=ending.reason, detail=ending.detail)


async def _word_landed(tree: CoderTree, commit: str) -> str:
    try:
        return word_landed_since(commit, await tree.landed_since(commit))
    except TreeFailed as exc:
        return word_landed_unlisted(commit, str(exc))


async def _has_commit(tree: CoderTree, states: Sequence[TaskState]) -> bool:
    commits = await tree.list_commits(await tree.base_commit(), await tree.head())
    messages = await tree.messages([commit.id for commit in commits])
    return has_commit_of_any(messages, [(state.task, state.fixes) for state in states])


def _message(state: TaskState, outcome: Outcome) -> str:
    return commit_message(state.task, outcome.summaries, fixes=state.fixes)
