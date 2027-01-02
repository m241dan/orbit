import asyncio
import random
from collections.abc import Awaitable, Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, AsyncExitStack, contextmanager, nullcontext
from dataclasses import dataclass, replace
from functools import partial, reduce
from typing import Literal, assert_never

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.appeal_repairs import AppealRepairs
from orbit.agent.application.carried_proofs import (
    ConfirmedProof,
    ProofRetry,
    ProofStore,
    read_session_proofs,
)
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.diffs import show_diff
from orbit.agent.application.finding_details import FindingDetails
from orbit.agent.application.lane_runner import (
    LaneParts,
    LaneRunner,
    LaneWork,
    RuntimePauses,
    run_in_role_workspace,
)
from orbit.agent.application.lanes import SessionGate
from orbit.agent.application.merge_holds import MergeHolds
from orbit.agent.application.outcomes import Outcome, UserStop, run_task_to_end
from orbit.agent.application.ports import CheckoutFailed, CoderTree, Reply, TreeFailed
from orbit.agent.application.proof_runs import ProofRuns
from orbit.agent.application.review_trace import Proving, Queued, ReviewTally, ReviewTracing
from orbit.agent.application.role_workspace import RunTask, enter_review_place
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.spec_change import read_spec_folder
from orbit.agent.application.tasks import Changed, Tasks
from orbit.agent.application.triggers import (
    FindingRound,
    Publishing,
    ReviewRound,
    TriggerEngine,
    note_triggers,
)
from orbit.agent.domain.agent_task import NO_PROOFS
from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.catalog import BUILT_IN_LABELS
from orbit.agent.domain.endings import REVIEW_STOPPED_BY_YOU
from orbit.agent.domain.finding_verdicts import (
    NO_HABITAT_TO_RUN,
    NOT_JUDGING,
    RUN_CUT_SHORT,
    BookedRole,
    BookedTask,
    GroupChoice,
    PendingReopenings,
    ProofRecheck,
    ProofUndecidedAt,
    Reopening,
    Verdict,
    add_reopenings,
    choose_review_group,
    give_verdict,
    judge_landed_runs,
    list_fixed_keys,
    list_landed_proofs,
    list_reopenings,
    mark_reopened,
    mark_undecided,
    refuse_unjudged,
    refuse_verdict,
    word_checkout_failed,
    word_own_findings,
    word_verdict_recorded,
)
from orbit.agent.domain.knowledge import (
    Bundle,
    is_bundle_file,
    list_concepts,
    parse_bundle,
    touched_concepts,
    word_concepts,
)
from orbit.agent.domain.mapped_paths import list_mapped_paths
from orbit.agent.domain.merge_holds import (
    BlockingTask,
    FindingFiling,
    FindingFix,
    FixReview,
    MergePassEnding,
)
from orbit.agent.domain.merge_pass import (
    NOT_A_MERGE_PASS,
    NOT_MERGING,
    Dismissal,
    ReviewSuggestion,
    TaskEnding,
    build_blocking_task,
    count_outcomes,
    end_task_in,
    find_filed_in,
    list_judged_fixes,
    list_proven,
    mark_dismissed,
    mark_filed,
    mark_task_ended,
    refuse_decision,
    refuse_filing,
    refuse_severity,
    refuse_undecided,
)
from orbit.agent.domain.proofs import (
    ALREADY_FIXED,
    FindingKey,
    Proof,
    ProofKind,
    ProofsUnread,
    StoredProof,
    find_spec_folder,
    name_proof_step,
    word_review_proofs_unread,
)
from orbit.agent.domain.proving import (
    NOT_PROVING,
    NOT_THE_PROVER,
    PROOF_UNSAVED,
    CannotProve,
    FinishProving,
    MergeReview,
    ProofAttachment,
    ProofChoice,
    ProofRefused,
    QueueProvers,
    add_prover,
    build_finding_values,
    can_say_unproven,
    choose_findings_to_prove,
    choose_review_step,
    count_proofs,
    find_proved_finding,
    finish_proving,
    is_proven_by,
    is_review_due,
    link_proved_finding,
    mark_proven,
    mark_unproven,
    start_proving,
    word_proof_confirmed,
    word_proof_note,
)
from orbit.agent.domain.reviews import (
    NOT_BOOKED_FOR_FINDINGS,
    Finding,
    FindingReport,
    FixedFinding,
    KnowledgeReview,
    LandedSince,
    LaneSnapshot,
    MergeBriefing,
    NamedWholeKind,
    OwnReview,
    ReviewGroup,
    ReviewJob,
    ReviewPlanner,
    ReviewTemplate,
    Severity,
    WaitingReview,
    add_own,
    blocking_roles,
    cap_report,
    drop_diff,
    fan_in_due_again,
    find_finished_bookings,
    find_review_field,
    finding_refusal,
    finished_fields,
    finished_values,
    kept_bookings,
    kept_groups,
    list_findings_by_task,
    list_fixed_findings,
    move_commit_review,
    move_review_values,
    narrow_lenses,
    pause_notice,
    pending_titles,
    quote_diff,
    quotes_diff,
    quotes_messages,
    raised_roles,
    refuse_report_in,
    review_over,
    review_values,
    runnable_tasks,
    set_review,
    tell_landed_since,
    with_finding,
    with_lens,
    with_task,
)
from orbit.agent.domain.role_lanes import review_lane, task_lanes
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.suggestions import (
    SuggestionPlacement,
    choose_suggestion_placement,
    find_suggestion_mode,
    suggested_task,
    suggestion_refusal,
    word_suggestion_added,
)
from orbit.agent.domain.tools import REPORT_FINDING, VERIFY_FINDING
from orbit.agent.domain.trees import NotTaken
from orbit.agent.domain.triggers import (
    FINDINGS_REPORTED,
    REVIEWS_FINISHED,
    SetOutcome,
    Trigger,
    TriggerEvent,
    keep_due,
    render_held_prompt,
    render_template,
    restart_counts,
    samples_concepts,
    split_wholes,
    trigger_place,
)
from orbit.agent.domain.usage_limits import RuntimeStop
from orbit.execution import ignore_change
from orbit.execution.cancelling import cancelling
from orbit.protocol import (
    CODER,
    FINAL_STATUSES,
    GIT_FAILED,
    REVIEW_ROLES,
    ErrorOccurred,
    Event,
    FindingState,
    Notice,
    ReviewStatus,
    TaskState,
)
from orbit.tracing import AttributeKey, Span, SpanEventName, current_span

_ENDED_FINDINGS: Mapping[TaskEnding, str] = {
    "fixed": AttributeKey.FINDINGS_FIXED,
    "given_up": AttributeKey.FINDINGS_GIVEN_UP,
}


class _PendingBooking:
    def __init__(
        self,
        job: ReviewJob,
        cause: Span,
        batch: str | None = None,
        own: Mapping[str, tuple[FixedFinding, ...]] | None = None,
        reopenings: tuple[Reopening, ...] = (),
    ) -> None:
        self.job = job
        self.cause = cause
        self.batch = batch
        self.own = own or {}
        self.reopenings = reopenings


@dataclass(frozen=True)
class _Booking:
    job: ReviewJob | None = None
    batch: str | None = None
    template: ReviewTemplate | None = None
    cause: Span | None = None
    tally: ReviewTally | None = None
    shown_job: ReviewJob | None = None


_NOT_BOOKED = _Booking()

type _RecheckEnd = Literal["finished", "cut_short"]


@dataclass(frozen=True)
class _Rechecked:
    rechecks: tuple[ProofRecheck, ...]
    end: _RecheckEnd


@dataclass(frozen=True)
class _PlannedRound:
    review: ReviewRound
    booking: _PendingBooking
    end: _RecheckEnd


@dataclass(frozen=True)
class _QueuedJob:
    queued: tuple[str, ...]
    end: _RecheckEnd


def _note_undecided(undecided: ProofUndecidedAt) -> ProofUndecidedAt:
    attributes = {
        AttributeKey.PROOF_STEP: name_proof_step(undecided.proof),
        AttributeKey.ERROR_MESSAGE: undecided.reason,
    }
    current_span().event(SpanEventName.PROOF_UNRUN, attributes)
    return undecided


def _note_if_undecided(recheck: ProofRecheck) -> ProofRecheck:
    return _note_undecided(recheck) if isinstance(recheck, ProofUndecidedAt) else recheck


def _raise_if_cut_short(end: _RecheckEnd) -> None:
    if end == "cut_short":
        raise asyncio.CancelledError


def _book_recording(
    book: Callable[[str, ReviewTemplate], None],
    record_booked: Callable[[], None],
    task_id: str,
    template: ReviewTemplate,
) -> None:
    book(task_id, template)
    record_booked()


def _load_bookings(snapshot: LaneSnapshot) -> dict[str, _Booking]:
    tasks = dict.fromkeys([*snapshot.batches, *snapshot.jobs, *snapshot.templates])
    return {
        task_id: _Booking(
            job=snapshot.jobs.get(task_id),
            batch=snapshot.batches.get(task_id),
            template=_drop_diff_of(snapshot.templates.get(task_id)),
        )
        for task_id in tasks
    }


def _drop_diff_of(template: ReviewTemplate | None) -> ReviewTemplate | None:
    return None if template is None else replace(template, values=drop_diff(template.values))


def _list_no_appeals() -> Sequence[Appeal]:
    return ()


def _clear_booking(booking: _Booking) -> _Booking:
    return replace(booking, job=None, batch=None)


def _move_booking(booking: _Booking, task_id: str, held: str | None, commit: str) -> _Booking:
    job = booking.job
    if job is None or (moved := move_commit_review(job, task_id, held, commit)) == job:
        return booking
    template = booking.template
    pointed = (
        None
        if template is None
        else replace(template, values=move_review_values(template.values, job, moved))
    )
    return replace(booking, job=moved, template=pointed)


@dataclass(frozen=True)
class _WholeReview:
    fired: Sequence[tuple[str, Trigger]]
    job: ReviewJob
    since: str | None

    @property
    def samples(self) -> bool:
        return any(samples_concepts(trigger) for _, trigger in self.fired)


@dataclass(frozen=True)
class ReviewHooks:
    wake_work: Callable[[], Awaitable[None]]
    changed: Changed
    gate: SessionGate
    tracing: ReviewTracing
    paused: Callable[[], str | None]
    post: Callable[[Event], None]
    pauses: RuntimePauses
    triggers: TriggerEngine
    ready: Callable[[str], bool]
    proofs: ProofRuns | None
    proof_store: ProofStore | None
    details: FindingDetails


class ReviewLane:
    """Blocking tasks its merge passes file hold merges through :attr:`holds`, once the session sets
    it; none hold them without. Each review is traced linked to the span current as it was
    queued."""

    def __init__(
        self, desk: AgentDesk, tasks: Tasks, planner: ReviewPlanner, hooks: ReviewHooks
    ) -> None:
        assert desk.agents.tree is not None
        self._desk = desk
        self._tree: CoderTree = desk.agents.tree
        self._tasks = tasks
        self._board = tasks.board
        self.planner = planner
        self._hooks = hooks
        self._publish = desk.publish
        self._bookings: dict[str, _Booking] = {}
        self._group_by_batch: dict[str, ReviewGroup] = {}
        self._severity_by_task: dict[str, Severity] = {}
        self._batches_finishing: set[str] = set()
        self._held_commit_by_task: dict[str, str] = {}
        self.holds: MergeHolds | None = None
        self.repairs: AppealRepairs | None = None
        self.appeals: Callable[[], Sequence[Appeal]] = _list_no_appeals
        self._triggers = hooks.triggers
        self.runner = self._runner(hooks)
        self._paused_noted = False
        self._status: ReviewStatus | None = None

    def _runner(self, hooks: ReviewHooks) -> LaneRunner:
        roles = self._desk.agents.roles
        lane = review_lane(roles)
        work = LaneWork(self._next_review, self._review, self._spent, self.planner.limits.slots)
        parts = LaneParts(
            self._desk,
            self._tasks,
            hooks.gate,
            hooks.paused,
            hooks.post,
            hooks.pauses,
            hooks.ready,
        )
        return LaneRunner(lane, task_lanes(roles).get(lane, frozenset()), parts, work)

    def snapshot(self) -> LaneSnapshot:
        return LaneSnapshot(
            planner=self.planner.snapshot(),
            jobs=self._list_jobs(),
            batches=self._list_batches(),
            templates={t: b.template for t, b in self._bookings.items() if b.template is not None},
            groups=dict(self._group_by_batch),
            severities=dict(self._severity_by_task),
        )

    def _list_jobs(self) -> dict[str, ReviewJob]:
        return {t: b.job for t, b in self._bookings.items() if b.job is not None}

    def _list_batches(self) -> dict[str, str]:
        return {t: b.batch for t, b in self._bookings.items() if b.batch is not None}

    def _find_booking(self, task_id: str) -> _Booking:
        return self._bookings.get(task_id, _NOT_BOOKED)

    def _change(self, task_id: str, change: Callable[[_Booking], _Booking]) -> None:
        booking = change(self._find_booking(task_id))
        if booking == _NOT_BOOKED:
            self._bookings.pop(task_id, None)
        else:
            self._bookings[task_id] = booking

    @property
    def running(self) -> bool:
        return self.runner.running

    @property
    def roles(self) -> frozenset[str]:
        return self.runner.roles

    @property
    def reviewing(self) -> tuple[str, ...] | None:
        """The tasks whose work the review running reviews, in task order; none when the lane is on
        no review, and empty for a review of no particular task."""
        review = self.runner.current
        if review is None or not self._is_review(review):
            return None
        booking = self._find_booking(review)
        job = booking.shown_job or booking.job
        return job.reviewed if job else ()

    @property
    def task(self) -> str | None:
        """The task of another role than the review roles that the lane is on; none when that's a
        review, or there's none."""
        task_id = self.runner.current if self.running else None
        return None if task_id is None or self._is_review(task_id) else task_id

    def on_stopped(self, stopped: Callable[[], None]) -> None:
        self.runner.on_stopped(stopped)

    def load(self, snapshot: LaneSnapshot) -> None:
        """Replace the lane's state with ``snapshot``'s; :meth:`end_interrupted` must follow."""
        self.planner.restore(snapshot.planner)
        self._bookings = _load_bookings(snapshot)
        self._group_by_batch = dict(snapshot.groups)
        self._severity_by_task = dict(snapshot.severities)
        self._status = self.status
        self._paused_noted = False

    async def end_interrupted(self, interrupted: Collection[str]) -> None:
        """End the reviews in ``interrupted``, stopped by a crash, never to run again, and settle
        each review restored still filling. The board and the review status aren't published: the
        switch's snapshot, which follows, shows them. The proofs of findings filed before the
        crash are given their tasks first."""
        if self._hooks.proof_store is not None:
            await self._hooks.proof_store.give_filed(self._group_by_batch)
        for task_id in interrupted:
            self._change(task_id, lambda booking: replace(booking, template=None))
            batch = self._find_booking(task_id).batch
            if batch is not None and batch in self.planner.open_batches:
                await self._end_quietly(task_id, batch)
                await self._hooks.changed()
        await self._settle_restored()
        self._status = self.status

    def resume_repairs(self) -> None:
        """Run again the repair tasks the appeals a session opened with still wait on."""
        if self.repairs is not None and self.repairs.is_waited_on():
            self.kick()

    def make_proof_retry(self) -> ProofRetry | None:
        """The retry giving the proofs of the findings filed in the lane's groups their tasks when
        a halted session resumes; none without a proof store."""
        store = self._hooks.proof_store
        return None if store is None else store.make_retry(lambda: self._group_by_batch)

    async def _settle_restored(self) -> None:
        finished = find_finished_bookings(
            self._list_batches(), self._group_by_batch, self.planner.filling, self._finished
        )
        for batch, task_id in finished.items():
            await self._end_quietly(task_id, batch)
            await self._hooks.changed()
        for batch, saved_group in tuple(self._group_by_batch.items()):
            if self.planner.filling(batch):
                await self._settle_filling(batch, self._with_finished(batch, saved_group))

    async def _settle_filling(self, batch: str, group: ReviewGroup) -> None:
        again = fan_in_due_again(group)
        restored = replace(group, stage="reviewing") if again else group
        self._group_by_batch[batch] = restored
        if not (is_review_due(restored) or review_over(restored, self._members(batch))):
            await self._show_findings((restored,), "quiet")
            return
        await self._settle(batch, restored, "quiet")
        await self._hooks.changed()

    def _with_finished(self, batch: str, group: ReviewGroup) -> ReviewGroup:
        finished = (
            task_id
            for task_id in self._members(batch)
            if task_id not in group.ended and self._finished(task_id)
        )
        return reduce(end_task_in, finished, group)

    def _finished(self, task_id: str) -> bool:
        state = self._board.find(task_id)
        return state is None or state.status in FINAL_STATUSES

    async def _end_quietly(self, task_id: str, batch: str) -> None:
        group = self._group_by_batch.get(batch)
        if group is None or not self.planner.filling(batch):
            await self._queue_quietly(self.planner.review_ended(batch))
            return
        await self._settle(batch, end_task_in(group, task_id), "quiet")

    async def book_held(
        self,
        state: TaskState,
        commit: str,
        concerns: tuple[str, ...],
        record_booked: Callable[[], None] = ignore_change,
    ) -> WaitingReview:
        """Book the commit review of the work of the task that ended as ``state``, committed
        waiting to merge as ``commit``, carrying the ``concerns`` its coder raised, queuing only the
        triggers ``review-rounds`` guards. Returns ``booked`` when it queued any, calling
        ``record_booked`` as it books each, before any save holds them, and otherwise
        ``at_landing``: the work is reviewed as it lands. A task whose work runs again books its
        rerun's commit as new work, the review booked before staying at the commit it read."""
        self._held_commit_by_task.pop(state.id, None)
        job = self.planner.book_held(state, commit, concerns)
        if job is None:
            return "at_landing"
        await self.note_pause()
        round_ = self._round(job)
        recording = replace(round_, book=partial(_book_recording, round_.book, record_booked))
        queued = await self._triggers.book_held(state, commit, recording)
        if queued:
            self._held_commit_by_task[state.id] = commit
        await self._queue_ended(queued)
        return "booked" if queued else "at_landing"

    async def landed(
        self,
        state: TaskState,
        commit: str,
        span: Span,
        concerns: tuple[str, ...],
        reviewed: WaitingReview,
    ) -> None:
        """Raise ``task_landed`` for the task that ended as ``state`` landing ``commit``, queue the
        reviews it makes due, carrying the ``concerns`` its coder raised, and end the batch it
        suggested into. Work whose review was ``booked`` as it waited books it no more: that review
        reads ``commit`` from now on. Its fixed findings are counted on ``span``, a
        :class:`~orbit.tracing.NoSpan` for work that landed after waiting; the task isn't looked
        up, as it may have been removed since it finished."""
        await self._end_filed(state, "fixed", span)
        job = self._find_landed_job(state, commit, concerns, reviewed)
        fired = self._triggers.fire_checks(await self._count(state, commit))
        wholes = self._start_wholes(fired, commit)
        end = await self._land(state, commit, job, reviewed)
        for whole in wholes:
            await self._queue_whole(whole)
        await self._ended(state.id)
        await self._hooks.changed()
        _raise_if_cut_short(end)

    def _find_landed_job(
        self, state: TaskState, commit: str, concerns: tuple[str, ...], reviewed: WaitingReview
    ) -> ReviewJob | None:
        held = self._held_commit_by_task.pop(state.id, None)
        if reviewed == "booked":
            self._move_review(state.id, held, commit)
            return None
        return self.planner.landed(state, commit, concerns)

    def _move_review(self, task_id: str, held: str | None, commit: str) -> None:
        self._bookings = {
            each: _move_booking(booking, task_id, held, commit)
            for each, booking in self._bookings.items()
        }
        self._group_by_batch = {
            batch: replace(group, job=move_commit_review(group.job, task_id, held, commit))
            for batch, group in self._group_by_batch.items()
        }

    async def _count(self, state: TaskState, commit: str) -> list[tuple[str, Trigger]]:
        counted = self._triggers.count(state, self.planner.counts)
        self.planner.counts = counted.counts
        sifted = await self._triggers.sift_bundle(counted.fires, commit)
        self.planner.counts = keep_due(self.planner.counts, sifted.held)
        return sifted.fire

    def _start_wholes(
        self, fired: Sequence[tuple[str, Trigger]], commit: str
    ) -> list[_WholeReview]:
        parted = split_wholes(fired)
        supers = parted.supers
        started = [self._super_review(supers, commit)] if supers else []
        return started + [self._start_named_review(*named, commit) for named in parted.named]

    async def _land(
        self, state: TaskState, commit: str, job: ReviewJob | None, reviewed: WaitingReview
    ) -> _RecheckEnd:
        """Book the reviews the landing of ``commit`` makes due. A cancel that cut the batch's proof
        rechecks short still books them, and is left in the result for the caller to raise."""
        await self.note_pause()
        own = job if job is not None and job.batch is None else None
        review = None if own is None else self._round(own)
        queued = (
            await self._triggers.land_booked(state, commit)
            if reviewed == "booked"
            else await self._triggers.landed(state, commit, review)
        )
        batch = await self._book_job(job if own is None else None, "published")
        await self._queue_ended((*queued, *batch.queued))
        return batch.end

    async def fire_review(self, name: str) -> None:
        """Fire the review trigger ``name`` by hand at the base's latest commit, its count
        starting again, as the kind of whole review its template makes; nothing is queued if the
        trigger is disabled."""
        fired = self._triggers.by_hand(name)
        if not fired:
            return
        try:
            commit = await self._tree.base_commit()
        except TreeFailed as exc:
            label = BUILT_IN_LABELS.get(name, name)
            await self._publish(ErrorOccurred(code=GIT_FAILED, message=f"{label} skipped: {exc}"))
            return
        self.planner.counts = restart_counts(self.planner.counts, (name,))
        for whole in self._start_wholes(fired, commit):
            await self._queue_whole(whole)

    def _super_review(self, fired: Sequence[tuple[str, Trigger]], commit: str) -> _WholeReview:
        since = self.planner.last_super_commit
        return _WholeReview(fired, self.planner.start_super_review(commit), since)

    def _start_named_review(
        self, heard: tuple[str, Trigger], kind: NamedWholeKind, commit: str
    ) -> _WholeReview:
        name, _ = heard
        since = self.planner.knowledge.commits.get(name)
        job = self.planner.start_named_review(name, commit, kind)
        return _WholeReview((heard,), job, since)

    async def _queue_whole(self, whole: _WholeReview) -> None:
        await self.note_pause()
        values = await self._whole_values(whole)
        queued = await self._triggers.fire_counted(whole.fired, values, self._round(whole.job))
        await self._queue_ended(queued)

    async def _whole_values(self, whole: _WholeReview) -> Mapping[str, str]:
        landed = await self._landed(whole)
        pending = pending_titles(self._board.list_unsettled())
        job = whole.job
        return review_values(job, self.planner.cap(job), pending, landed)

    async def set_finished(self, outcome: SetOutcome) -> tuple[str, ...]:
        """Raise ``set_finished`` for a named set's run ending as ``outcome`` says, booking the
        tasks of finding roles into one review of its report, and run them; returns the ids
        queued."""
        job = set_review(outcome.name, outcome.commit)
        queued = await self._triggers.set_finished(outcome, self._round(job))
        await self._queue_ended(queued)
        return queued

    async def ended(self, state: TaskState, stop: RuntimeStop | None = None) -> None:
        """The task that ended as ``state`` finished without landing anything, or was stopped by
        ``stop``, which leaves it to run again and its batch as it is. The findings filed in a task
        that gave up are given up; the task isn't looked up, as it may have been removed."""
        self._held_commit_by_task.pop(state.id, None)
        if stop is None and state.status == "gave_up":
            await self._end_filed(state, "given_up", current_span())
        job = self.planner.ended(state)
        await self._queue(job)
        if stop is None:
            await self._ended(state.id)

    async def hear_proven(self, state: TaskState) -> None:
        """The task that ended as ``state`` landed nothing, as the proofs it carries already pass
        at the base: the findings filed in it are fixed, with :data:`ALREADY_FIXED` as their
        reason, and its batch counts it finished without listing it as missing. The task isn't
        looked up, as it may have been removed."""
        await self._end_filed(state, "fixed", current_span(), ALREADY_FIXED)
        await self._queue(self.planner.hear_proven(state))
        await self._ended(state.id)

    async def _end_filed(
        self, state: TaskState, ending: TaskEnding, span: Span, reason: str | None = None
    ) -> None:
        fixed = self._board.list_fixed(state)
        count = sum(len(find_filed_in(group, fixed)) for group in self._group_by_batch.values())
        if not count:
            return
        self._group_by_batch = {
            batch: mark_task_ended(group, fixed, ending, reason)
            for batch, group in self._group_by_batch.items()
        }
        span.set_attributes({_ENDED_FINDINGS[ending]: count})
        await self._show_findings(self._group_by_batch.values())

    async def _show_findings(
        self, groups: Iterable[ReviewGroup], publishing: Publishing = "published"
    ) -> None:
        shown = (
            (task_id, findings)
            for group in groups
            for task_id, findings in list_findings_by_task(group).items()
        )
        for task_id, findings in shown:
            await self._set_findings(task_id, findings, publishing)
        await self._hooks.details.keep(self._group_by_batch)

    async def _set_findings(
        self, task_id: str, findings: tuple[FindingState, ...], publishing: Publishing
    ) -> None:
        state = self._board.find(task_id)
        if state is None or state.findings == findings:
            return
        if publishing == "quiet":
            self._board.set_findings(task_id, findings)
            return
        await self._tasks.change_task(task_id, lambda board: board.set_findings(task_id, findings))

    def _prune(self) -> None:
        holds = self.holds
        fixes = () if holds is None else holds.fixes
        if fixes is not None:
            self._group_by_batch = kept_groups(
                self._group_by_batch, self.planner.open_batches, self._board.find, fixes
            )
        filed = self._filed_tasks()
        self._severity_by_task = {t: s for t, s in self._severity_by_task.items() if t in filed}
        self._prune_bookings()

    def _prune_bookings(self) -> None:
        held = self._held_batches()
        live = {*self.planner.open_batches, *self._group_by_batch, *held}
        runnable = runnable_tasks(self._board.tasks)
        kept = kept_bookings(self._list_batches(), self._list_jobs(), runnable, live, held)
        pruned = ((t, b if t in kept else _clear_booking(b)) for t, b in self._bookings.items())
        self._bookings = {t: b for t, b in pruned if b != _NOT_BOOKED}

    def _held_batches(self) -> set[str]:
        holds = self.holds
        checking = () if holds is None else holds.checking
        return {hold.batch for hold in checking if hold.batch is not None}

    def _filed_tasks(self) -> set[str | None]:
        return {
            finding.task for group in self._group_by_batch.values() for finding in group.findings
        }

    async def removed(self, task_id: str, state: TaskState) -> None:
        """Task ``task_id``, which was ``state``, was taken off the board. A review's batch ends as
        if it suggested nothing, or, for a task of a review that keeps a group, the task counts as
        ended; any other task leaves its batch."""
        self._held_commit_by_task.pop(task_id, None)
        self._change(
            task_id, lambda booking: replace(booking, shown_job=None, cause=None, template=None)
        )
        batch = self._find_booking(task_id).batch
        if batch is None:
            await self._end_repair(task_id)
            await self._queue(self.planner.removed(state))
            return
        self._change(task_id, _clear_booking)
        group = self._group_by_batch.get(batch)
        if group is not None and self.planner.filling(batch):
            await self._settle(batch, end_task_in(group, task_id), "published")
            return
        open_batch = batch in self.planner.open_batches
        await self._queue(self.planner.review_ended(batch) if open_batch else None)

    async def edited(self, state: TaskState) -> None:
        """A task was edited back to pending, as ``state``, so its batch waits for it again, or,
        when it's the fix of a blocking finding's unchecked hold, a fix batch of its own; it isn't
        looked up for its batch, as it may have been removed since it was edited."""
        self.planner.reopened(state)
        await self.reopen_fix(state.id)

    async def reopen_fix(self, task_id: str) -> None:
        """Have task ``task_id``, set to run again, checked as the fix of the blocking findings'
        unchecked holds it fixes, up its chain of fixes: it goes into a fix batch of its own, as a
        new fix does, whose review decides the holds once it lands. A task already in an open
        batch is left in it."""
        holds = self.holds
        state = self._board.find(task_id)
        if holds is None or state is None:
            return
        fixed = self._board.list_fixed(state)
        if not holds.is_unchecked_fix(fixed) or state.batch in self.planner.open_batches:
            return

        def reopen(board: TaskBoard) -> str:
            batch = self.planner.open_fix_batch(state.round)
            board.set_batch(task_id, batch)
            self.planner.added(batch, task_id)
            return batch

        batch = await self._tasks.change_task(task_id, reopen)
        await holds.hear_reopened_fix(fixed, batch)

    def joined(self, task_id: str) -> None:
        """Task ``task_id`` was added to fix another; if that one is in a batch, so is it."""
        batch = self._board.get(task_id).batch
        if batch is not None and batch in self.planner.open_batches:
            self.planner.added(batch, task_id)

    async def suggest(self, task_id: str, suggestion: ReviewSuggestion) -> Reply:
        """Queue review task ``task_id``'s ``suggestion`` unless it's refused, counting it on the
        review's span either way; a merge pass's suggestion files the findings it names."""
        tally = self._find_booking(task_id).tally or ReviewTally()
        reply = await self._suggestion(task_id, suggestion)
        tally.count(refused=reply.is_error)
        return reply

    async def _suggestion(self, task_id: str, suggestion: ReviewSuggestion) -> Reply:
        batch = self._find_booking(task_id).batch
        if batch is None:
            return Reply("Only reviews orbit queued itself can suggest tasks.", is_error=True)
        roles = self._desk.agents.roles
        title = suggestion.title
        elsewhere = self._filed_elsewhere(batch)
        refusal = (
            suggestion_refusal(roles)
            or self._filing_refusal(task_id, batch, suggestion)
            or self.planner.refusal(batch, title, self._board.tasks, elsewhere)
        )
        if refusal is not None:
            return Reply(refusal, is_error=True)
        filed = self._blocking(batch, suggestion)
        new_id, placed, placement = await self._add(task_id, batch, suggestion, filed)
        mode = placement.mode
        await self._hold(filed, FindingFix(new_id, placed, mode))
        return Reply(word_suggestion_added(mode, new_id))

    async def _hold(self, filed: BlockingTask | None, fix: FindingFix) -> None:
        if filed is not None and self.holds is not None:
            await self.holds.hold_finding(filed, fix)

    async def _add(
        self,
        task_id: str,
        batch: str,
        suggestion: ReviewSuggestion,
        filed: BlockingTask | None,
    ) -> tuple[str, str, SuggestionPlacement]:
        review = self._board.get(task_id)
        roles = self._desk.agents.roles
        title = suggestion.title
        task = suggested_task(roles[CODER], title, suggestion.prompt, review.task.skills)
        filing = self._filing(filed)
        severity: Severity = "normal" if filing == "stepped_in" else suggestion.severity
        mode = find_suggestion_mode(roles, review.task.role)
        place = trigger_place(self._desk.agents.triggers, review.origin)
        placement = choose_suggestion_placement(mode, filing, place)

        with self._open_carry() as carry:

            def add(board: TaskBoard) -> tuple[str, str, SuggestionPlacement]:
                round = self.planner.round_of(batch)
                fix_first = placement.position == "first"
                placed = self.planner.open_fix_batch(round) if fix_first else batch
                new_id = board.add_suggestion(task, placed, round, placement, review.origin)
                carry(new_id)
                self.planner.added(placed, new_id, title)
                self._file(batch, suggestion.findings, new_id, severity)
                return new_id, placed, placement

            added = await self._tasks.change(add)
            await self._carry_proofs(batch, suggestion.findings, added[0])
        group = self._group_by_batch.get(batch)
        await self._show_findings(() if group is None else (group,))
        return added

    def _open_carry(self) -> AbstractContextManager[Callable[[str], None]]:
        store = self._hooks.proof_store
        return nullcontext(ignore_change) if store is None else store.open_carry()

    async def _carry_proofs(self, batch: str, findings: Sequence[str], task_id: str) -> None:
        store = self._hooks.proof_store
        group = self._group_by_batch.get(batch)
        if store is None or group is None:
            return
        await store.give_task(batch, list_proven(group, findings), task_id)

    def _filing(self, filed: BlockingTask | None) -> FindingFiling | None:
        holds = self.holds
        return None if filed is None or holds is None else holds.filing_of(filed)

    def _blocking(self, batch: str, suggestion: ReviewSuggestion) -> BlockingTask | None:
        group = self._group_by_batch.get(batch)
        return None if group is None else build_blocking_task(group, suggestion)

    def _filed_elsewhere(self, batch: str) -> int:
        group = self._group_by_batch.get(batch)
        tasks = {finding.task for finding in group.findings} if group is not None else set()
        return sum(self._outside(task_id, batch) for task_id in tasks)

    def _outside(self, task_id: str | None, batch: str) -> bool:
        state = self._board.find(task_id)
        return state is not None and state.batch != batch

    def _filing_refusal(self, task_id: str, batch: str, suggestion: ReviewSuggestion) -> str | None:
        group = self._group_by_batch.get(batch)
        findings, severity = suggestion.findings, suggestion.severity
        if group is None or task_id not in group.merges:
            return NOT_A_MERGE_PASS if findings else refuse_severity((), severity)
        return refuse_filing(group, findings, severity)

    def _file(self, batch: str, findings: Sequence[str], task_id: str, severity: Severity) -> None:
        if not findings:
            return
        self._group_by_batch[batch] = mark_filed(self._group_by_batch[batch], findings, task_id)
        self._severity_by_task[task_id] = severity

    async def dismiss(self, task_id: str, dismissed: Dismissal) -> Reply:
        batch = self._merging_in(task_id)
        if batch is None:
            return Reply(NOT_MERGING, is_error=True)
        group = self._group_by_batch[batch]
        refusal = refuse_decision(group, dismissed.finding)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        self._group_by_batch[batch] = mark_dismissed(group, dismissed)
        await self._show_findings((self._group_by_batch[batch],))
        await self._hooks.changed()
        return Reply(f"Dismissed {dismissed.finding}.")

    def completion_refusal(self, task_id: str) -> str | None:
        merging = self._merging_in(task_id)
        if merging is not None:
            return refuse_undecided(self._group_by_batch[merging])
        reviewing = self._reviewing_in(task_id)
        groups = self._group_by_batch
        return None if reviewing is None else refuse_unjudged(groups, reviewing, task_id)

    async def verify(self, task_id: str, verdict: Verdict) -> Reply:
        """Record batch review lens task ``task_id``'s ``verdict`` on one of its own findings,
        refused unless it's one the task was given and has none yet; an unresolved one is reopened
        as a new undecided finding of the review, for its merge pass."""
        batch = self._reviewing_in(task_id)
        if batch is None:
            return Reply(NOT_JUDGING, is_error=True)
        refusal = refuse_verdict(self._group_by_batch, batch, task_id, verdict.finding)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        self._group_by_batch = give_verdict(self._group_by_batch, batch, task_id, verdict)
        await self._show_findings(self._group_by_batch.values())
        await self._hooks.changed()
        return Reply(word_verdict_recorded(verdict))

    def _merging_in(self, task_id: str) -> str | None:
        batch = self._find_booking(task_id).batch
        group = None if batch is None else self._group_by_batch.get(batch)
        merging = group is not None and task_id in group.merges and task_id not in group.ended
        return batch if merging else None

    async def report(self, task_id: str, report: FindingReport) -> Reply:
        batch = self._reviewing_in(task_id)
        if batch is None:
            return Reply(NOT_BOOKED_FOR_FINDINGS, is_error=True)
        group = self._group_by_batch[batch]
        reporter = self._board.get(task_id).task.role
        limits = self.planner.limits
        role = self._desk.agents.roles[reporter]
        capped = cap_report(report, group.job, self._desk.agents.checks.sets)
        refusal = refuse_report_in(group.job) or finding_refusal(
            group, reporter, role, capped, limits.lens_findings
        )
        if refusal is not None:
            return Reply(refusal, is_error=True)
        self._group_by_batch[batch], finding = with_finding(group, reporter, capped, task_id)
        await self._show_findings((self._group_by_batch[batch],))
        tally = self._find_booking(task_id).tally
        if tally is not None:
            tally.found()
        await self._hooks.changed()
        return Reply(f"Recorded as {finding.id}.")

    async def cannot_prove(self, task_id: str, unproven: CannotProve) -> Reply:
        """Record that prover task ``task_id`` can't prove its finding, refused unless it's the
        prover booked for that finding and the finding still waits for it."""
        batch = self._find_proving_batch(task_id, unproven.finding)
        if batch is None:
            return Reply(NOT_THE_PROVER, is_error=True)
        group = self._group_by_batch[batch]
        self._group_by_batch[batch] = mark_unproven(group, unproven.finding, unproven.reason)
        await self._show_findings((self._group_by_batch[batch],))
        await self._hooks.changed()
        return Reply(f"Recorded: {unproven.finding} is unproven.")

    async def attach_proof(
        self, task_id: str, attachment: ProofAttachment, copy_root: str
    ) -> Reply:
        """Confirm prover task ``task_id``'s proof, read from its copy at ``copy_root``, refused
        unless it's the prover booked for the finding and the finding still waits for it; a
        confirmed proof is saved and its finding proven."""
        proofs, store = self._hooks.proofs, self._hooks.proof_store
        if proofs is None or store is None:
            return Reply(NO_PROOFS, is_error=True)
        batch = self._find_proving_batch(task_id, attachment.finding)
        if batch is None:
            return Reply(NOT_PROVING, is_error=True)
        commit = self._group_by_batch[batch].job.commits[-1]
        try:
            confirmed = await proofs.confirm(task_id, commit, attachment, copy_root)
        except TreeFailed as error:
            return Reply(f"Git failed reading your proof: {error}", is_error=True)
        if isinstance(confirmed, ProofRefused):
            return Reply(confirmed.reason, is_error=True)
        return await self._keep_proof(task_id, batch, store, confirmed)

    async def _keep_proof(
        self, task_id: str, batch: str, store: ProofStore, confirmed: ConfirmedProof
    ) -> Reply:
        finding = confirmed.attachment.finding
        if self._find_proving_batch(task_id, finding) != batch:
            return Reply(NOT_PROVING, is_error=True)
        if not await store.keep(batch, finding, confirmed):
            return Reply(PROOF_UNSAVED, is_error=True)
        kind = confirmed.attachment.kind
        note = word_proof_note(confirmed.attachment, confirmed.output)
        proven = self._prove_finding(batch, task_id, finding, kind, note)
        if any(is_proven_by(group, task_id, finding) for group in proven):
            self._refresh_proving(task_id, batch)
        await self._show_findings(proven)
        await self._hooks.changed()
        return Reply(word_proof_confirmed(finding))

    def _prove_finding(
        self, batch: str, task_id: str, finding: str, kind: ProofKind, note: str
    ) -> list[ReviewGroup]:
        """Prove ``finding`` of ``batch``, if it's still there; returns its review, if it is."""
        self._group_by_batch = {
            each: mark_proven(group, task_id, finding, kind, note) if each == batch else group
            for each, group in self._group_by_batch.items()
        }
        return [group for each, group in self._group_by_batch.items() if each == batch]

    def _refresh_proving(self, task_id: str, batch: str) -> None:
        tally = self._find_booking(task_id).tally or ReviewTally()
        tally.proving = self._describe_proving(task_id, batch)

    def find_lens(self, stored: StoredProof) -> str | None:
        """The lens that raised the finding ``stored`` proves, while its review holds it."""
        finding = self.find_finding(stored.proof.batch, stored.proof.finding)
        return None if finding is None else finding.role

    def find_finding(self, batch: str, finding_id: str) -> Finding | None:
        """The finding ``finding_id`` of batch ``batch``, while its review holds it."""
        group = self._group_by_batch.get(batch)
        findings = () if group is None else group.findings
        return next((each for each in findings if each.id == finding_id), None)

    def _find_proving_batch(self, task_id: str, finding: str) -> str | None:
        batch = self._find_booking(task_id).batch
        group = None if batch is None else self._group_by_batch.get(batch)
        return batch if can_say_unproven(group, task_id, finding) else None

    def _reviewing_in(self, task_id: str) -> str | None:
        batch = self._find_booking(task_id).batch
        group = None if batch is None else self._group_by_batch.get(batch)
        reviewing = group is not None and task_id not in group.ended
        return batch if reviewing and self._board.find(task_id) is not None else None

    def cancel(self, task_id: str) -> None:
        """Stop review task ``task_id`` if it's running; the lane and its other tasks carry on."""
        self.runner.cancel(task_id)

    def kick(self) -> None:
        """Run the reviews waiting, as many at once as the lane's slots allow, unless this orbit is
        read-only or the session is halted; those queued meanwhile wait on the board for a slot."""
        self.runner.kick()

    async def stop(self) -> None:
        """Stop every review running, and wait for them all to; they run again once kicked."""
        await self.runner.stop()

    async def close(self) -> None:
        """Stop the reviews running for good: a kick from now on runs none."""
        await self.runner.close()

    async def _queue(self, job: ReviewJob | None) -> None:
        await self.note_pause()
        batch = await self._book_job(job, "published")
        await self._queue_ended(batch.queued)
        _raise_if_cut_short(batch.end)

    async def _book_job(self, job: ReviewJob | None, publishing: Publishing) -> _QueuedJob:
        """Book ``job``'s round and the reviews it queues, publishing as ``publishing`` says. A
        cancel that cut its proof rechecks short still books it, and is left in the result for the
        caller to raise."""
        planned = None if job is None else await self._review_round(job)
        queued = (
            () if planned is None else await self._triggers.reviewed(planned.review, publishing)
        )
        if planned is not None:
            await self._merge_reopenings(planned.booking, publishing)
            await self._show_findings(self._group_by_batch.values(), publishing)
        self._prune()
        await self._check_fixes()
        return _QueuedJob(queued, "finished" if planned is None else planned.end)

    async def _queue_ended(self, queued: tuple[str, ...]) -> None:
        await self._publish_status()
        await self._hooks.changed()
        self._triggers.run(queued)

    async def _queue_quietly(self, job: ReviewJob | None) -> None:
        _raise_if_cut_short((await self._book_job(job, "quiet")).end)

    async def _check_fixes(self) -> None:
        holds = self.holds
        if holds is None:
            return
        open_batches = self.planner.open_batches
        unreviewed = tuple(
            hold
            for hold in holds.checking
            if hold.batch not in open_batches and not self._reviewed_by(hold.batch, hold.lens)
        )
        if unreviewed:
            await holds.hear_unreviewed(unreviewed)

    def _reviewed_by(self, batch: str | None, lens: str) -> bool:
        return any(
            job.batch == batch and self._role_of(task_id) == lens
            for task_id, job in self._list_jobs().items()
        )

    def _role_of(self, task_id: str) -> str | None:
        state = self._board.find(task_id)
        return None if state is None else state.task.role

    def _round(self, job: ReviewJob) -> ReviewRound:
        raised = raised_roles(job, self._group_by_batch.values(), self._board.tasks)
        return ReviewRound(job, partial(self._book, _PendingBooking(job, current_span())), raised)

    async def _review_round(self, job: ReviewJob) -> _PlannedRound:
        """The round of ``job``, its lenses that raised findings its batch fixed booked to give
        each a verdict and briefed on them. The landed proofs of those findings run first, at the
        batch's last commit, in one checkout: a finding whose proof fails is reopened for the
        batch's merge pass, left out of its lens's briefing, and raises nothing for it. A cancel
        during those runs leaves every proof not run, and is told in the result rather than raised,
        so the round is booked all the same. At the last round it's a verdict-only check, queuing
        only the lenses briefed on their own findings."""
        roles = self._desk.agents.roles
        verifiers = {name for name, role in roles.items() if VERIFY_FINDING in role.granted_tools}
        fixed = list_fixed_findings(job, self._group_by_batch, self._board.tasks, verifiers)
        proofs = await self._read_proofs(list_fixed_keys(fixed)) if fixed else ()
        rechecked = await self._recheck_proofs(job, list_landed_proofs(fixed, proofs))
        rechecks = rechecked.rechecks
        reopenings = list_reopenings(self._group_by_batch, rechecks)
        self._group_by_batch = mark_reopened(self._group_by_batch, rechecks)
        kept = list_fixed_findings(job, self._group_by_batch, self._board.tasks, verifiers)
        appeals = self.appeals()
        own = {
            role: word_own_findings(items, proofs, appeals, rechecks)
            for role, items in kept.items()
        }
        raised = raised_roles(job, self._group_by_batch.values(), self._board.tasks)
        lenses = narrow_lenses(job.scope, raised, kept)
        booking = _PendingBooking(job, current_span(), own=kept, reopenings=reopenings)
        review = ReviewRound(job, partial(self._book, booking), lenses, own)
        return _PlannedRound(review, booking, rechecked.end)

    async def _recheck_proofs(self, job: ReviewJob, proofs: Sequence[Proof]) -> _Rechecked:
        if not proofs:
            return _Rechecked((), "finished")
        commit = job.commits[-1]
        try:
            rechecks = await self._run_landed(commit, proofs)
        except asyncio.CancelledError:
            cut = mark_undecided(proofs, commit, RUN_CUT_SHORT)
            return _Rechecked(tuple(_note_undecided(each) for each in cut), "cut_short")
        return _Rechecked(tuple(_note_if_undecided(each) for each in rechecks), "finished")

    async def _run_landed(self, commit: str, proofs: Sequence[Proof]) -> tuple[ProofRecheck, ...]:
        runs = self._hooks.proofs
        if runs is None:
            return mark_undecided(proofs, commit, NO_HABITAT_TO_RUN)
        try:
            ran = await runs.run_landed(commit, proofs)
        except TreeFailed as error:
            return mark_undecided(proofs, commit, word_checkout_failed(str(error)))
        if isinstance(ran, ProofRefused):
            return mark_undecided(proofs, commit, ran.reason)
        return judge_landed_runs(proofs, commit, ran.outcomes)

    async def _read_proofs(self, findings: Collection[FindingKey]) -> Sequence[StoredProof]:
        newest = await read_session_proofs(
            partial(self._desk.newest_proofs, findings), word_review_proofs_unread
        )
        return () if isinstance(newest, ProofsUnread) else newest

    def _book(self, booking: _PendingBooking, task_id: str, template: ReviewTemplate) -> None:
        if booking.batch is None:
            booking.batch = self.planner.open_batch(booking.job)
        batch = booking.batch
        self._record(task_id, batch, booking, template)
        role: BookedRole = "lens" if self._is_lens(task_id) else "other"
        choice = self._choose_group(booking, batch, BookedTask(task_id, role))
        if choice.group is not None:
            booked = (
                with_lens(choice.group, task_id)
                if role == "lens"
                else with_task(choice.group, task_id)
            )
            owned = add_own(booked, task_id, self._find_own(booking, task_id))
            self._group_by_batch[batch] = self._add_reopenings(booking, owned, choice.reporter)

    async def _merge_reopenings(self, booking: _PendingBooking, publishing: Publishing) -> None:
        """Open the group of ``booking``'s batch review for the reopenings no booked task took,
        reported in its lone booked task if it has one, and fan it in for its merge pass."""
        choice = self._choose_group(booking, booking.batch, None)
        if choice.group is None:
            return
        if booking.batch is None:
            booking.batch = self.planner.open_batch(booking.job)
        batch = booking.batch
        self._group_by_batch[batch] = self._add_reopenings(booking, choice.group, choice.reporter)
        await self._fan_in(batch, self._group_by_batch[batch], publishing)
        await self._close_if_over(batch, publishing)

    def _choose_group(
        self, booking: _PendingBooking, batch: str | None, booked: BookedTask | None
    ) -> GroupChoice:
        pending: PendingReopenings = "pending" if booking.reopenings else "none"
        group = None if batch is None else self._group_by_batch.get(batch)
        members = () if batch is None else self._members(batch)
        return choose_review_group(group, booking.job, members, booked, pending)

    def _add_reopenings(
        self, booking: _PendingBooking, group: ReviewGroup, task_id: str | None
    ) -> ReviewGroup:
        reopenings, booking.reopenings = booking.reopenings, ()
        return add_reopenings(group, reopenings, task_id)

    def _find_own(self, booking: _PendingBooking, task_id: str) -> tuple[FixedFinding, ...]:
        role = self._board.get(task_id).task.role
        return booking.own.get(role, ()) if self._is_lens(task_id) else ()

    def _record(
        self, task_id: str, batch: str, booking: _PendingBooking, template: ReviewTemplate
    ) -> None:
        kept = template if quotes_messages(booking.job) else None
        self._change(
            task_id,
            lambda booked: replace(
                booked,
                job=booking.job,
                batch=batch,
                cause=booking.cause,
                template=kept or booked.template,
            ),
        )

    def _is_lens(self, task_id: str) -> bool:
        role = self._desk.agents.roles.get(self._board.get(task_id).task.role)
        return role is not None and REPORT_FINDING in role.granted_tools

    def _members(self, batch: str) -> tuple[str, ...]:
        return tuple(task_id for task_id, booked in self._bookings.items() if booked.batch == batch)

    async def _landed(self, whole: _WholeReview) -> LandedSince:
        commit = whole.job.commits[0]
        landed = replace(await self._since_super(whole.since, commit), since=whole.since)
        match whole.job.kind:
            case KnowledgeReview():
                return await self._with_concepts(landed, whole)
            case OwnReview():
                return landed
            case _:
                return replace(landed, sampled=await self._sample(commit, landed.files))

    async def _with_concepts(self, landed: LandedSince, whole: _WholeReview) -> LandedSince:
        bundle = await self._read_bundle(whole.job.commits[0], whole.fired)
        if bundle is None:
            return landed
        touched = await asyncio.to_thread(touched_concepts, bundle.concepts, landed.files)
        sampled = (
            self.planner.sample_concepts(bundle.concepts, touched, random.sample)
            if whole.samples
            else ()
        )
        return replace(
            landed,
            touched_concepts=word_concepts(touched, bundle.unreadable),
            sampled_concepts=tuple(concept.path for concept in sampled),
            every_concept=list_concepts(bundle),
        )

    async def _read_bundle(
        self, commit: str, fired: Sequence[tuple[str, Trigger]]
    ) -> Bundle | None:
        try:
            tracked = await self._tree.tracked_files(commit)
            texts = await self._tree.read_files(
                commit, [path for path in tracked if is_bundle_file(path)]
            )
        except TreeFailed as exc:
            note_triggers(SpanEventName.TRIGGER_BUNDLE_UNREAD, fired, lambda _: True, exc)
            return None
        return await asyncio.to_thread(parse_bundle, texts)

    async def _tell_landed(self, task_id: str, job: ReviewJob) -> ReviewTemplate | None:
        template = self._find_booking(task_id).template
        if template is None:
            return None
        subjects = await self._landed_after(job.commits[-1])
        told = tell_landed_since(template.values, subjects)
        stored = render_held_prompt(template.template, told)
        if stored != self._board.get(task_id).task.prompt:
            await self._tasks.change_task(task_id, lambda board: board.set_prompt(task_id, stored))
        return replace(template, values=told)

    async def _brief_reviewer(self, task_id: str, job: ReviewJob) -> str:
        told = await self._tell_landed(task_id, job)
        if told is None:
            return self._board.get(task_id).task.prompt
        diff = await self._show_quoted_diff(told, job)
        return render_template(told.template, quote_diff(told.values, diff))

    async def _show_quoted_diff(self, template: ReviewTemplate, job: ReviewJob) -> str:
        if not quotes_diff(template.template):
            return ""
        return await show_diff(self._tree, job.commits)

    async def _landed_after(self, commit: str) -> tuple[str, ...]:
        try:
            return tuple(await self._tree.landed_since(commit))
        except TreeFailed:
            return ()

    async def _since_super(self, since: str | None, commit: str) -> LandedSince:
        if since is None:
            return LandedSince()
        try:
            subjects = await self._tree.landed_since(since, commit)
            files = await self._tree.changed_files(since, commit)
        except TreeFailed:
            return LandedSince()
        return LandedSince(tuple(subjects), tuple(files))

    async def _sample(self, commit: str, changed: Sequence[str]) -> tuple[str, ...]:
        try:
            tracked = await self._tree.tracked_files(commit)
        except TreeFailed:
            return ()
        mapped = list_mapped_paths(self._desk.agents.skill_mappings)
        return self.planner.sample(tracked, mapped, changed, random.sample)

    @property
    def status(self) -> ReviewStatus:
        return ReviewStatus(paused=self.planner.paused, open_batches=len(self.planner.open_batches))

    async def _publish_status(self) -> None:
        status = self.status
        if status != self._status:
            self._status = status
            await self._publish(status)

    async def note_pause(self) -> None:
        if self.planner.paused and not self._paused_noted:
            await self._publish(Notice(message=pause_notice(self.planner.limits.rounds)))
        self._paused_noted = self.planner.paused

    def _next_review(self, tried: Collection[str]) -> str | None:
        return self._board.next_runnable(skip=tried, roles=self.runner.roles)

    def _spent(self) -> set[str]:
        return {t for t, b in self._list_batches().items() if self._ended_in(t, b)}

    def _ended_in(self, task_id: str, batch: str) -> bool:
        group = self._group_by_batch.get(batch)
        ended = group is not None and task_id in group.ended
        return ended or not self.planner.filling(batch)

    def _is_review(self, task_id: str) -> bool:
        """Whether task ``task_id`` is a review: a review role's task, or one taken off the board.
        It must agree with :func:`~orbit.agent.domain.reviews.holds_diff`, as only a review is
        briefed with the diff its task held back."""
        state = self._board.find(task_id)
        return state is None or state.task.role in REVIEW_ROLES

    async def _review(self, task_id: str) -> None:
        if not self._is_review(task_id):
            run = partial(self.runner.run_in_workspace, task_id)
            with self._lens_traced(task_id):
                await self._run_and_end(task_id, run)
            return
        self._change(task_id, lambda booking: replace(booking, shown_job=booking.job))
        try:
            with self._traced(task_id):
                await self._run_and_end(task_id, partial(self._run_review, task_id))
        finally:
            self._change(task_id, lambda booking: replace(booking, shown_job=None))

    def _lens_traced(self, task_id: str) -> AbstractContextManager[None]:
        lens = self._find_booking(task_id).job is not None and self._is_lens(task_id)
        return self._traced(task_id) if lens else nullcontext()

    async def _run_and_end(self, task_id: str, run: Callable[[], Awaitable[bool]]) -> None:
        again = False
        try:
            again = await run()
        finally:
            if not again:
                await self._ended(task_id)

    async def _run_review(self, task_id: str) -> bool:
        run = partial(self._reviewed, task_id)
        stop = UserStop(REVIEW_STOPPED_BY_YOU)
        outcome = await run_task_to_end(self._tasks, task_id, run, stop, self._publish)
        return await self.runner.ran(task_id, outcome)

    @contextmanager
    def _traced(self, task_id: str) -> Iterator[None]:
        tracing = self._hooks.tracing
        with tracing.review(self._board, task_id, self._queued(task_id)) as tally:
            self._change(task_id, lambda booking: replace(booking, tally=tally))
            try:
                yield
            finally:
                self._change(task_id, lambda booking: replace(booking, tally=None))

    def _queued(self, task_id: str) -> Queued | None:
        booking = self._find_booking(task_id)
        job, batch = booking.job, booking.batch
        if job is None or batch is None:
            return None
        state = self._board.find(task_id)
        lens = state.task.role if state is not None and self._is_lens(task_id) else None
        proving = self._describe_proving(task_id, batch)
        return Queued(job, batch, self.planner.cap_of(batch), booking.cause, lens, proving)

    def _describe_proving(self, task_id: str, batch: str) -> Proving | None:
        group = self._group_by_batch.get(batch)
        finding = None if group is None else find_proved_finding(group, task_id)
        return None if finding is None else Proving(finding.role, finding.kind, finding.proof_kind)

    async def _ended(self, task_id: str) -> None:
        if not cancelling():
            self._change(task_id, lambda booking: replace(booking, cause=None, template=None))
            await self._end_repair(task_id)
            await self._after(task_id, self._find_booking(task_id).batch)

    async def _end_repair(self, task_id: str) -> None:
        if self.repairs is not None:
            await self.repairs.end(task_id)

    async def _reviewed(self, task_id: str) -> Outcome:
        job = self._find_booking(task_id).job
        return await self.runner.alone(task_id, partial(self._run_reviewer, task_id, job))

    async def _run_reviewer(self, task_id: str, job: ReviewJob | None) -> Outcome:
        repairs = self.repairs
        if job is None and repairs is not None and repairs.is_repair(task_id):
            return await repairs.run(task_id)
        if job is None:
            return await run_in_role_workspace(task_id, self._tasks, self._desk)
        agent_run = AgentRun(task_id, self._tasks, None, self._desk)
        agent_run.replace_prompt(await self._brief_reviewer(task_id, job))
        async with AsyncExitStack() as stack:
            place = await self._enter_checkout(stack, task_id, job)
            return await agent_run.run(NotTaken(), place.root, place=place)

    async def _enter_checkout(
        self, stack: AsyncExitStack, task_id: str, job: ReviewJob
    ) -> RunPlace:
        """The checkout review task ``task_id`` reads ``job`` in; when the held commit it names is
        gone, as the work landed rebased since the review started, the commit it landed as."""
        try:
            return await self._enter_at(stack, task_id, job)
        except CheckoutFailed:
            landed = self._find_booking(task_id).job
            if landed is None or landed.commits == job.commits:
                raise
            return await self._enter_at(stack, task_id, landed)

    async def _enter_at(self, stack: AsyncExitStack, task_id: str, job: ReviewJob) -> RunPlace:
        role_name = self._board.get(task_id).task.role
        role = self._desk.agents.roles.get(role_name)
        workspace: Workspace = "snapshot" if role is None else role.workspace
        place = enter_review_place(self._desk, workspace, job.commits[-1], RunTask(role_name))
        return await stack.enter_async_context(place)

    async def _after(self, task_id: str, batch: str | None) -> None:
        if batch is None or not self.planner.filling(batch):
            return
        group = self._group_by_batch.get(batch)
        if group is None:
            await self._close_review(batch, "published")
            return
        ended = end_task_in(group, task_id)
        self._count_outcomes(task_id, ended)
        await self._settle(batch, ended, "published")

    def _count_outcomes(self, task_id: str, group: ReviewGroup) -> None:
        tally = self._find_booking(task_id).tally
        if tally is not None and task_id in group.merges:
            tally.outcomes = count_outcomes(group)
            tally.proofs = count_proofs(group)

    async def _settle(self, batch: str, group: ReviewGroup, publishing: Publishing) -> None:
        self._group_by_batch[batch] = group
        if is_review_due(group) and batch not in self._batches_finishing:
            await self._fan_in(batch, group, publishing)
        await self._show_findings((self._group_by_batch.get(batch, group),), publishing)
        await self._close_if_over(batch, publishing)

    async def _close_if_over(self, batch: str, publishing: Publishing) -> None:
        settled = self._group_by_batch[batch]
        if batch not in self._batches_finishing and review_over(settled, self._members(batch)):
            await self._close_review(batch, publishing)

    async def _fan_in(self, batch: str, group: ReviewGroup, publishing: Publishing) -> None:
        self._batches_finishing.add(batch)
        try:
            queued = await self._prove_or_merge(batch, group, publishing)
        finally:
            self._batches_finishing.discard(batch)
        if publishing == "published":
            await self._queue_ended(queued)

    async def _prove_or_merge(
        self, batch: str, group: ReviewGroup, publishing: Publishing
    ) -> tuple[str, ...]:
        choice = choose_findings_to_prove(
            group, self._desk.agents.roles, self.planner.limits.proofs
        )
        step = choose_review_step(group, choice)
        match step:
            case FinishProving():
                provers = {task_id: self._board.find(task_id) for task_id in group.provers}
                return await self._merge(batch, finish_proving(group, provers), publishing)
            case MergeReview():
                return await self._merge(batch, group, publishing)
            case QueueProvers(choice=chosen):
                return await self._prove(batch, group, chosen, publishing)
            case _:
                assert_never(step)

    async def _prove(
        self, batch: str, group: ReviewGroup, choice: ProofChoice, publishing: Publishing
    ) -> tuple[str, ...]:
        queued = await self._queue_provers(batch, group, choice.prove, publishing)
        booked = self._group_by_batch[batch]
        if not booked.provers:
            return await self._merge(batch, group, publishing)
        self._group_by_batch[batch] = start_proving(booked, choice, self.planner.limits.proofs)
        return queued

    async def _queue_provers(
        self, batch: str, group: ReviewGroup, finding_ids: Sequence[str], publishing: Publishing
    ) -> tuple[str, ...]:
        spec = await self._find_spec_folder(group.job)
        by_id = {finding.id: finding for finding in group.findings}
        rounds = [
            self._build_prover_round(batch, group.job, by_id[finding_id], spec)
            for finding_id in finding_ids
        ]
        event = TriggerEvent(FINDINGS_REPORTED, {"review": find_review_field(group.job)})
        return await self._triggers.fan_out(event, rounds, publishing)

    async def _find_spec_folder(self, job: ReviewJob) -> str:
        configured = self._desk.agents.spec_folder
        try:
            at = await read_spec_folder(self._tree, configured, job.commits[-1])
        except TreeFailed:
            return find_spec_folder((), configured)
        return at.folder

    def _build_prover_round(
        self, batch: str, job: ReviewJob, finding: Finding, spec: str
    ) -> FindingRound:
        values = build_finding_values(finding, job.commits[-1], spec)
        booking = _PendingBooking(job, current_span(), batch)
        review = ReviewRound(job, partial(self._book_prover, booking, finding))
        return FindingRound(values, review)

    def _book_prover(
        self, booking: _PendingBooking, finding: Finding, task_id: str, template: ReviewTemplate
    ) -> None:
        batch = booking.batch
        assert batch is not None
        self._record(task_id, batch, booking, template)
        self._group_by_batch[batch] = add_prover(self._group_by_batch[batch], finding.id, task_id)
        self._board.set_proves(task_id, link_proved_finding(finding))

    async def _merge(
        self, batch: str, group: ReviewGroup, publishing: Publishing
    ) -> tuple[str, ...]:
        self._group_by_batch[batch] = replace(group, stage="merging")
        return await self._raise_finished(batch, group, publishing)

    async def _raise_finished(
        self, batch: str, group: ReviewGroup, publishing: Publishing
    ) -> tuple[str, ...]:
        job = group.job
        event = TriggerEvent(REVIEWS_FINISHED, finished_fields(job, group.findings))
        values = partial(self._finished_values, batch, group)
        review = ReviewRound(job, partial(self._book, _PendingBooking(job, current_span(), batch)))
        return await self._triggers.fan_in(event, values, review, publishing)

    async def _finished_values(self, batch: str, group: ReviewGroup) -> Mapping[str, str]:
        job = group.job
        landed = await self._landed_after(job.commits[-1])
        messages = await self._messages_of(job)
        pending = pending_titles(self._board.list_unsettled())
        briefing = MergeBriefing(pending, landed, messages)
        return finished_values(job, group.findings, self.planner.cap_of(batch), briefing)

    async def _messages_of(self, job: ReviewJob) -> tuple[str, ...]:
        if not quotes_messages(job):
            return ()
        try:
            return tuple(await self._tree.messages(job.commits))
        except TreeFailed:
            return ()

    async def _close_review(self, batch: str, publishing: Publishing) -> None:
        await self._hear_fix_review(batch)
        job = self.planner.review_ended(batch)
        if publishing == "quiet":
            await self._queue_quietly(job)
            return
        await self._queue(job)
        if batch in self.planner.open_batches or self._fixes_waiting():
            await self._hooks.wake_work()

    async def _hear_fix_review(self, batch: str) -> None:
        holds = self.holds
        job = self._job_of(batch)
        if holds is None or job is None or job.batch is None:
            return
        await holds.hear_fix_review(self._fix_review(batch, job.batch))

    def _fix_review(self, batch: str, reviewed: str) -> FixReview:
        completed = self._completed_in(self._members(batch))
        group = self._group_by_batch.get(batch)
        if group is None:
            return FixReview(reviewed, completed)
        merged: MergePassEnding = "completed" if self._completed_in(group.merges) else "incomplete"
        groups = self._group_by_batch.values()
        verified = list_judged_fixes(groups, "verified")
        reopened = list_judged_fixes(groups, "reopened")
        return FixReview(reviewed, completed, blocking_roles(group), merged, verified, reopened)

    def _completed_in(self, tasks: Iterable[str]) -> frozenset[str]:
        states = (self._board.find(task_id) for task_id in tasks)
        return frozenset(s.task.role for s in states if s is not None and s.status == "completed")

    def _job_of(self, batch: str) -> ReviewJob | None:
        group = self._group_by_batch.get(batch)
        booked = (
            job for task_id in self._members(batch) if (job := self._find_booking(task_id).job)
        )
        return group.job if group is not None else next(booked, None)

    def _fixes_waiting(self) -> bool:
        holds = self.holds
        open_batches = self.planner.open_batches
        return holds is not None and any(hold.batch in open_batches for hold in holds.checking)
