from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial, reduce
from typing import Literal

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.diffs import show_diff
from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.spec_change import read_spec_folder
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import build_checks_values
from orbit.agent.domain.finding_verdicts import VERDICT_CHECK_TEMPLATE, build_verdict_check_values
from orbit.agent.domain.mapped_paths import list_mapped_paths
from orbit.agent.domain.reviews import (
    ReviewJob,
    ReviewTemplate,
    commit_review,
    drop_diff,
    hold_diff,
    holds_diff,
    pending_titles,
    quote_diff,
    quotes_diff,
    review_skills,
    review_values,
)
from orbit.agent.domain.roles import Role, enabled_roles, role_task
from orbit.agent.domain.shared_test_changes import (
    find_shared_test_changes,
    is_briefed_on_test_changes,
    keep_test_changes,
    word_test_changes,
)
from orbit.agent.domain.template_variables import (
    OWN_FINDINGS,
    TASK,
    TASK_SKILLS,
    TEST_CHANGES,
    TRIGGER,
)
from orbit.agent.domain.tools import REPORT_FINDING
from orbit.agent.domain.triggers import (
    BUNDLE_PRESENT,
    COMMITS,
    MANUAL,
    REVIEW_FIELD,
    REVIEW_ROUNDS,
    SCENARIO_SAVED,
    SCHEDULE,
    SESSION_STARTED,
    TASK_FINISHED,
    TASK_LANDED,
    Counted,
    SetOutcome,
    Sifted,
    Trigger,
    TriggerEvent,
    count_landing,
    drop_held_for_checks,
    drop_unready,
    fires_by_hand,
    firing_roles,
    held_back,
    listening,
    narrow_to_raised,
    needs_bundle,
    needs_paths,
    note_skipped_reviews,
    reads_paths,
    render_held_prompt,
    render_template,
    set_finished_event,
    set_finished_values,
    sift_bundle,
    sift_changes,
    verification_state,
)
from orbit.agent.domain.weakened_tests import (
    WeakenedTests,
    find_weakened_tests,
    word_weakened_tests,
)
from orbit.protocol import (
    CODER,
    Notice,
    QueuedAs,
    TaskSpec,
    TaskState,
)
from orbit.tracing import AttributeKey, SpanEventName, current_span

Publishing = Literal["published", "quiet"]

Values = Callable[[], Awaitable[Mapping[str, str] | None]]
"""The gatherer of an event's template values, but the trigger's name; it returns none when they
can't be gathered, and then no trigger fires."""

Kick = Callable[[str], None]

RunChecks = Callable[[str, str], None]
"""Run the set named first, as the trigger named second fired, in the background."""

CountReady = Callable[[], int]
"""Count the scenarios ready to run now, as ``scenario-ready`` decides from them."""

HearLanded = Callable[[TaskState], Awaitable[None]]
"""Hear the task that ended as the state given landing, before the triggers it raises fire."""


@dataclass(frozen=True)
class ReviewRound:
    """The review ``job``, each task queued for it booked with ``book``; ``raised`` are the
    lenses that raised a finding its batch's tasks were filed for, and ``own_findings`` the
    briefing on their own findings it fixed, by role."""

    job: ReviewJob
    book: Callable[[str, ReviewTemplate], None]
    raised: frozenset[str] = frozenset()
    own_findings: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class FindingRound:
    values: Mapping[str, str]
    review: ReviewRound


Brief = Literal["trigger", "verdicts"]
"""What a firing's tasks are briefed with: each trigger's own prompt, or, at a batch review's
verdict-only check, the verdict check on the lens's own findings."""


@dataclass(frozen=True)
class _Firing:
    listening: list[tuple[str, Trigger]]
    values: Mapping[str, str]
    review: ReviewRound | None
    brief: Brief
    counted: bool = False
    books: Literal["guarded", "every", "lenses"] = "guarded"
    event: TriggerEvent | None = None

    def review_of(self, trigger: Trigger, role: Role) -> ReviewRound | None:
        return self.review if self._books(trigger, role) else None

    def queues(
        self, trigger: Trigger, specs: Mapping[str, Role]
    ) -> list[tuple[str, ReviewRound | None]]:
        raised = () if self.review is None else self.review.raised
        roles = firing_roles(trigger, enabled_roles(specs), self.event, raised)
        return [(role, self.review_of(trigger, specs[role])) for role in roles]

    def choose_template(self, trigger: Trigger) -> str:
        return _choose_template(trigger, self.brief)

    def _books(self, trigger: Trigger, role: Role) -> bool:
        if self.books == "lenses":
            return REPORT_FINDING in role.granted_tools
        return self.books == "every" or self.counted or REVIEW_ROUNDS in trigger.guards


@dataclass(frozen=True)
class TriggerHooks:
    kick: Kick
    run_checks: RunChecks
    count_ready: CountReady
    hear_landed: HearLanded


async def _no_values() -> Mapping[str, str]:
    return {}


async def _given(values: Mapping[str, str]) -> Mapping[str, str]:
    return values


class TriggerEngine:
    """What raises an event runs the tasks it queued, with :meth:`run`, once it has done with
    them."""

    def __init__(self, desk: AgentDesk, tasks: Tasks, hooks: TriggerHooks) -> None:
        self._desk = desk
        self._tasks = tasks
        self._kick = hooks.kick
        self._run_checks = hooks.run_checks
        self._count_ready = hooks.count_ready
        self._hear_landed = hooks.hear_landed

    async def started(self) -> tuple[str, ...]:
        """Raise ``session_started``; returns the ids of the tasks queued."""
        fields = {"verification": verification_state(self._desk.agents.checks.task_checks)}
        event = TriggerEvent(SESSION_STARTED, fields)
        return await self.fire(event, partial(_given, self._describe_checks_field()))

    def _describe_checks_field(self) -> Mapping[str, str]:
        agents = self._desk.agents
        return build_checks_values(agents.checks, agents.machine)

    async def landed(
        self, state: TaskState, commit: str, review: ReviewRound | None = None
    ) -> tuple[str, ...]:
        """Raise ``task_landed`` for the task that ended as ``state`` landing ``commit``; returns
        the ids of the tasks queued."""
        await self._hear_landed(state)
        return await self._fire_landed(self._list_firing_triggers(), state, commit, review)

    async def book_held(
        self, state: TaskState, commit: str, review: ReviewRound
    ) -> tuple[str, ...]:
        """Raise ``task_landed`` for the work of the task that ended as ``state``, committed
        waiting to merge as ``commit``, firing only the triggers ``review-rounds`` guards, each task
        queued booked into ``review``; returns their ids. The task isn't heard landing: its landing
        does that, with :meth:`land_booked`."""
        guarded = _keep_guarded(self._list_firing_triggers())
        return await self._fire_landed(guarded, state, commit, review)

    async def land_booked(self, state: TaskState, commit: str) -> tuple[str, ...]:
        """Raise ``task_landed`` for the task that ended as ``state`` landing ``commit``, whose
        review :meth:`book_held` booked as it waited, firing every trigger but those
        ``review-rounds`` guards; returns the ids of the tasks queued."""
        await self._hear_landed(state)
        unguarded = _drop_guarded(self._list_firing_triggers())
        return await self._fire_landed(unguarded, state, commit, None)

    async def _fire_landed(
        self,
        triggers: Mapping[str, Trigger],
        state: TaskState,
        commit: str,
        review: ReviewRound | None,
    ) -> tuple[str, ...]:
        fields = {"role": state.task.role, "origin": state.origin, REVIEW_FIELD: "commit"}
        event = TriggerEvent(TASK_LANDED, fields, state, (commit,))
        job = commit_review(state.id, commit) if review is None else review.job
        values = partial(self._values, job, state.task.skills)
        return await self._fire_among(triggers, event, values, review)

    async def finished(self, state: TaskState) -> tuple[str, ...]:
        """Raise ``task_finished`` for the task that ended as ``state``; returns the ids of the
        tasks queued."""
        fields = {"role": state.task.role, "origin": state.origin, "status": state.status}
        return await self.fire(TriggerEvent(TASK_FINISHED, fields, state), _no_values)

    async def reviewed(self, review: ReviewRound, publishing: Publishing) -> tuple[str, ...]:
        """Fire the triggers ``review-rounds`` guards on ``task_landed`` for ``review``, of a batch
        that's done; returns the ids of the tasks queued. Quietly, the tasks are queued without
        publishing the board, running them or noting the reviews held back, and none is returned."""
        fired = await self._batch_firing(review)
        if publishing == "quiet":
            return self._add_quietly(fired.firing)
        queued = () if fired.firing is None else await self._queue(fired.firing)
        board = self._tasks.board
        found = (board.find(task_id) for task_id in review.job.reviewed)
        prompts = [state.task.prompt for state in found if state is not None]
        await self._note_skipped(fired, prompts)
        return queued

    async def fan_in(
        self, event: TriggerEvent, values: Values, review: ReviewRound, publishing: Publishing
    ) -> tuple[str, ...]:
        """Raise ``event`` for ``review``, whose lenses have all ended, each task queued booked into
        the review; returns their ids, for :meth:`run`. Quietly, the tasks are queued without
        publishing the board or running them, and none is returned."""
        firing = await self._fan_in_firing(event, values, review)
        if publishing == "quiet":
            return self._add_quietly(firing)
        return () if firing is None else await self._queue(firing)

    async def fan_out(
        self, event: TriggerEvent, findings: Sequence[FindingRound], publishing: Publishing
    ) -> tuple[str, ...]:
        """Raise ``event`` once for each of ``findings``, with its own values, each task queued
        booked into its review; returns their ids, for :meth:`run`. Quietly, the tasks are queued
        without publishing the board or running them, and none is returned."""
        firings = [
            await self._fan_in_firing(event, partial(_given, finding.values), finding.review)
            for finding in findings
        ]
        queued = self._add_each(firings)
        if publishing == "quiet":
            return ()
        if queued:
            await self._tasks.publish()
        return queued

    def _add_each(self, firings: Sequence[_Firing | None]) -> tuple[str, ...]:
        board = self._tasks.board
        return tuple(
            task_id
            for firing in firings
            if firing is not None
            for task_id in self._add(board, firing)
        )

    def _add_quietly(self, firing: _Firing | None) -> tuple[str, ...]:
        if firing is not None:
            self._add(self._tasks.board, firing)
        return ()

    async def _fan_in_firing(
        self, event: TriggerEvent, values: Values, review: ReviewRound
    ) -> _Firing | None:
        firing = await self._firing(self._list_firing_triggers(), event, values, review)
        return None if firing is None else replace(firing, books="every")

    async def set_finished(
        self, outcome: SetOutcome, review: ReviewRound | None = None
    ) -> tuple[str, ...]:
        """Raise ``set_finished`` for a named set's run that ended as ``outcome`` says, the tasks of
        finding roles booked into ``review``, if given; returns the ids of the tasks queued, for
        :meth:`run`."""
        event = set_finished_event(outcome)
        values = partial(_given, set_finished_values(outcome))
        firing = await self._firing(self._list_firing_triggers(), event, values, review)
        return () if firing is None else await self._queue(replace(firing, books="lenses"))

    async def fire_scenario_saved(self) -> tuple[str, ...]:
        """Raise ``scenario_saved`` for a scenario whose files were saved; returns the ids of the
        tasks queued, for :meth:`run`."""
        return await self.fire(TriggerEvent(SCENARIO_SAVED, {}), _no_values)

    async def scheduled(self, names: Collection[str]) -> tuple[str, ...]:
        """Raise ``schedule`` for the triggers ``names``, whose cron expressions came due; returns
        the ids of the tasks queued, for :meth:`run`."""
        return await self._fire_named(names, TriggerEvent(SCHEDULE, {}), _no_values)

    async def fire_by_hand(self, name: str) -> tuple[str, ...]:
        """Raise ``manual`` for the trigger ``name``, whatever its own event, if it fires by hand;
        returns the ids of the tasks queued, for :meth:`run`."""
        fired = self.by_hand(name)
        if not fired:
            return ()
        event = TriggerEvent(MANUAL, {})
        firing = _Firing(fired, self._describe_checks_field(), None, "trigger", event=event)
        return await self._queue(firing)

    async def _fire_named(
        self, names: Collection[str], event: TriggerEvent, values: Values
    ) -> tuple[str, ...]:
        triggers = {
            name: trigger for name, trigger in self._list_firing_triggers().items() if name in names
        }
        firing = await self._firing(triggers, event, values, None)
        return () if firing is None else await self._queue(firing)

    async def fire(
        self, event: TriggerEvent, values: Values, review: ReviewRound | None = None
    ) -> tuple[str, ...]:
        """Fire the triggers listening for ``event``, with ``review`` the review due on it, if any,
        publishing the board if any task was queued; returns their ids, for :meth:`run`."""
        return await self._fire_among(self._list_firing_triggers(), event, values, review)

    async def _fire_among(
        self,
        triggers: Mapping[str, Trigger],
        event: TriggerEvent,
        values: Values,
        review: ReviewRound | None,
    ) -> tuple[str, ...]:
        fired = await self._sift(triggers, event, values, review, "trigger")
        queued = () if fired.firing is None else await self._queue(fired.firing)
        prompts = () if event.cause is None else (event.cause.task.prompt,)
        await self._note_skipped(fired, prompts)
        return queued

    def count(self, state: TaskState, counts: Mapping[str, int]) -> Counted:
        """Count the landing of the task that ended as ``state`` toward the ``commits`` triggers,
        from ``counts``, the landings counted toward each since it last fired; returns the counts
        after it and the triggers that fire, for :meth:`fire_counted`."""
        fields = {"role": state.task.role, "origin": state.origin}
        event = TriggerEvent(COMMITS, fields, state)
        roles = enabled_roles(self._desk.agents.roles)
        unsettled = self._tasks.board.list_unsettled()
        return count_landing(self._list_firing_triggers(), event, roles, counts, unsettled)

    async def sift_bundle(self, fired: Sequence[tuple[str, Trigger]], commit: str) -> Sifted:
        """The triggers ``fired`` on a landing of ``commit``, sifted by the files it tracks; if git
        can't list them, every one fires, the failure noted on the span current."""
        if not needs_bundle(fired):
            return Sifted(list(fired), [])
        tree = self._desk.agents.tree
        assert tree is not None
        try:
            tracked = await tree.tracked_files(commit)
        except TreeFailed as exc:
            note_triggers(SpanEventName.TRIGGER_BUNDLE_FAILED, fired, _is_bundle_guarded, exc)
            return Sifted(list(fired), [])
        return sift_bundle(fired, tracked)

    def fire_checks(self, fired: Sequence[tuple[str, Trigger]]) -> list[tuple[str, Trigger]]:
        """Run the checks of each of ``fired`` that runs them; returns the others, which queue
        tasks, for :meth:`fire_counted`."""
        for name, trigger in fired:
            if trigger.checks is not None:
                self._run_checks(trigger.checks, name)
        return [(name, trigger) for name, trigger in fired if trigger.checks is None]

    def by_hand(self, name: str) -> list[tuple[str, Trigger]]:
        """The trigger ``name``, by name, if it fires when fired by hand; empty otherwise."""
        trigger = self._list_firing_triggers().get(name)
        roles = enabled_roles(self._desk.agents.roles)
        return [] if trigger is None or not fires_by_hand(trigger, roles) else [(name, trigger)]

    async def fire_counted(
        self, fired: Sequence[tuple[str, Trigger]], values: Mapping[str, str], review: ReviewRound
    ) -> tuple[str, ...]:
        """Queue the tasks of ``fired``, their guards decided already, each reviewing ``review``,
        publishing the board if any was queued; returns their ids, for :meth:`run`."""
        return await self._queue(_Firing(list(fired), values, review, "trigger", counted=True))

    def run(self, task_ids: Collection[str]) -> None:
        """Run the tasks ``task_ids`` still on the board, each in its role's lane if that starts by
        itself."""
        board = self._tasks.board
        found = (board.find(task_id) for task_id in task_ids)
        roles = dict.fromkeys(state.task.role for state in found if state is not None)
        for role in roles:
            self._kick(role)

    async def _batch_firing(self, review: ReviewRound) -> _Fired:
        job = review.job
        guarded = _keep_guarded(self._list_firing_triggers())
        fields = {"role": CODER, "origin": job.origin, REVIEW_FIELD: "batch"}
        event = TriggerEvent(TASK_LANDED, fields, commits=job.commits)
        if job.scope == "verdicts":
            triggers = narrow_to_raised(guarded, review.raised)
            verdicts = partial(_given, build_verdict_check_values(job))
            return await self._sift(triggers, event, verdicts, review, "verdicts")
        skills = review_skills(job, self._tasks.board.find)
        values = partial(self._values, job, skills)
        fired = await self._sift(guarded, event, values, review, "trigger")
        return replace(fired, firing=await self._show_test_changes(fired.firing, event))

    async def _show_test_changes(
        self, firing: _Firing | None, event: TriggerEvent
    ) -> _Firing | None:
        if firing is None or not self._is_any_briefed_on_test_changes(firing):
            return firing
        try:
            changed = await self._changed_paths(event)
        except TreeFailed as exc:
            _note_test_changes_failed(exc)
            return firing
        weakened = word_weakened_tests(await self._find_weakened_tests(event))
        words = word_test_changes(find_shared_test_changes(changed), weakened)
        return replace(firing, values={**firing.values, TEST_CHANGES: words})

    async def _find_weakened_tests(self, event: TriggerEvent) -> WeakenedTests:
        globs = [glob for entry in self._desk.agents.checks.test_paths for glob in entry.paths]
        if not globs or not event.commits:
            return WeakenedTests()
        tree = self._desk.agents.tree
        assert tree is not None
        try:
            patches = await tree.read_patches(event.commits)
            at = await read_spec_folder(tree, self._desk.agents.spec_folder, event.commits[-1])
        except TreeFailed as exc:
            _note_test_changes_failed(exc)
            return WeakenedTests()
        return find_weakened_tests(patches, globs, at.folder)

    def _is_any_briefed_on_test_changes(self, firing: _Firing) -> bool:
        specs = self._desk.agents.roles
        return any(
            is_briefed_on_test_changes(role)
            for _, trigger in firing.listening
            for role, _ in firing.queues(trigger, specs)
        )

    def _list_firing_triggers(self) -> dict[str, Trigger]:
        verification = verification_state(self._desk.agents.checks.task_checks)
        checked = drop_held_for_checks(self._desk.agents.triggers, verification)
        return drop_unready(checked, self._count_ready())

    async def _firing(
        self,
        triggers: Mapping[str, Trigger],
        event: TriggerEvent,
        values: Values,
        review: ReviewRound | None,
    ) -> _Firing | None:
        return (await self._sift(triggers, event, values, review, "trigger")).firing

    async def _sift(
        self,
        triggers: Mapping[str, Trigger],
        event: TriggerEvent,
        values: Values,
        review: ReviewRound | None,
        brief: Brief,
    ) -> _Fired:
        roles = enabled_roles(self._desk.agents.roles)
        job, raised = (None, frozenset[str]()) if review is None else (review.job, review.raised)
        sifted = await self._within_paths(listening(triggers, event, roles, job, raised), event)
        given = await values() if sifted.fire else None
        firing = None if given is None else _Firing(sifted.fire, given, review, brief, event=event)
        shown = await self._show_firing_diff(firing)
        return _Fired(shown, sifted.held, frozenset(roles), event, raised)

    async def _show_firing_diff(self, firing: _Firing | None) -> _Firing | None:
        if firing is None or firing.event is None or firing.event.name != TASK_LANDED:
            return firing
        if not self._keeps_diff(firing):
            return replace(firing, values=hold_diff(firing.values))
        tree = self._desk.agents.tree
        assert tree is not None
        diff = await show_diff(tree, firing.event.commits)
        return replace(firing, values=quote_diff(firing.values, diff))

    def _keeps_diff(self, firing: _Firing) -> bool:
        specs = self._desk.agents.roles
        return any(
            not _holds_diff(review, role)
            for _, trigger in firing.listening
            if trigger.prompt is not None and quotes_diff(firing.choose_template(trigger))
            for role, review in firing.queues(trigger, specs)
        )

    async def _within_paths(self, found: list[tuple[str, Trigger]], event: TriggerEvent) -> Sifted:
        if not needs_paths(found):
            return Sifted(found, [])
        try:
            changed = await self._changed_paths(event)
        except TreeFailed as exc:
            note_triggers(SpanEventName.TRIGGER_PATHS_FAILED, found, reads_paths, exc)
            return Sifted(found, [])
        mapped = list_mapped_paths(self._desk.agents.skill_mappings)
        return sift_changes(found, changed, mapped)

    async def _changed_paths(self, event: TriggerEvent) -> list[str]:
        tree = self._desk.agents.tree
        assert tree is not None
        return [
            path
            for commit in event.commits
            for path in await tree.changed_files(f"{commit}^", commit)
        ]

    async def _note_skipped(self, fired: _Fired, prompts: Sequence[str]) -> None:
        note = note_skipped_reviews(fired.held, prompts, fired.roles, fired.event, fired.raised)
        if note is not None:
            await self._desk.publish(Notice(message=note))

    async def _queue(self, firing: _Firing) -> tuple[str, ...]:
        queued = self._add(self._tasks.board, firing)
        if queued:
            await self._tasks.publish()
        return queued

    def _add(self, board: TaskBoard, firing: _Firing) -> tuple[str, ...]:
        before = board.list_unsettled()

        def fire_next(queued: tuple[str, ...], named: tuple[str, Trigger]) -> tuple[str, ...]:
            adding = _Adding(board, (*before, *(board.get(task_id) for task_id in queued)))
            return (*queued, *self._fire_one(adding, *named, firing))

        return reduce(fire_next, firing.listening, ())

    def _fire_one(
        self, adding: _Adding, name: str, trigger: Trigger, firing: _Firing
    ) -> tuple[str, ...]:
        if trigger.checks is None:
            return self._add_tasks(adding, name, trigger, firing)
        if firing.counted or not held_back(trigger, None, adding.seen):
            self._run_checks(trigger.checks, name)
        return ()

    def _add_tasks(
        self, adding: _Adding, name: str, trigger: Trigger, firing: _Firing
    ) -> tuple[str, ...]:
        assert trigger.prompt is not None
        prompt = render_template(firing.choose_template(trigger), {**firing.values, TRIGGER: name})
        if not firing.counted and held_back(trigger, prompt, adding.seen):
            return ()
        pairs = firing.queues(trigger, self._desk.agents.roles)
        return tuple(
            self._add_one(adding.board, _queue_for(name, trigger, firing, role, review), review)
            for role, review in pairs
        )

    def _add_one(self, board: TaskBoard, queued: _Queued, review: ReviewRound | None) -> str:
        role = queued.role
        spec = self._desk.agents.roles[role]
        skills = () if review is None else review_skills(review.job, board.find)
        prompt = queued.held if _holds_diff(review, role) else queued.prompt
        task = role_task(role, spec, prompt, skills)
        queued_as: QueuedAs = "task" if review is None else "review"
        task_id = _added(board, task, queued.name, queued.trigger, queued_as)
        if review is not None:
            board.set_reviewed(task_id, review.job.reviewed)
            review.book(task_id, queued.template)
        return task_id

    async def _values(self, job: ReviewJob, skills: Sequence[str]) -> Mapping[str, str]:
        cap = self._desk.agents.review_limits.suggestions
        pending = pending_titles(self._tasks.board.list_unsettled())
        landing = {TASK: ", ".join(job.reviewed), TASK_SKILLS: ", ".join(skills)}
        return review_values(job, cap, pending) | landing


@dataclass(frozen=True)
class _Fired:
    firing: _Firing | None
    held: list[tuple[str, Trigger]]
    roles: frozenset[str]
    event: TriggerEvent
    raised: frozenset[str]


@dataclass(frozen=True)
class _Adding:
    board: TaskBoard
    seen: tuple[TaskState, ...]


@dataclass(frozen=True)
class _Queued:
    name: str
    trigger: Trigger
    role: str
    prompt: str
    held: str
    template: ReviewTemplate


def _queue_for(
    name: str,
    trigger: Trigger,
    firing: _Firing,
    role: str,
    review: ReviewRound | None,
) -> _Queued:
    template = firing.choose_template(trigger)
    values = {**firing.values, TRIGGER: name}
    own = {} if review is None else review.own_findings
    briefed = {**values, OWN_FINDINGS: own[role]} if role in own else values
    told = keep_test_changes(role, briefed)
    prompt = render_template(template, told)
    held = render_held_prompt(template, told)
    return _Queued(name, trigger, role, prompt, held, ReviewTemplate(template, drop_diff(told)))


def _choose_template(trigger: Trigger, brief: Brief) -> str:
    assert trigger.prompt is not None
    return VERDICT_CHECK_TEMPLATE if brief == "verdicts" else trigger.prompt


def _keep_guarded(triggers: Mapping[str, Trigger]) -> dict[str, Trigger]:
    return {name: trigger for name, trigger in triggers.items() if REVIEW_ROUNDS in trigger.guards}


def _drop_guarded(triggers: Mapping[str, Trigger]) -> dict[str, Trigger]:
    return {
        name: trigger for name, trigger in triggers.items() if REVIEW_ROUNDS not in trigger.guards
    }


def _holds_diff(review: ReviewRound | None, role: str) -> bool:
    return review is not None and holds_diff(role)


def note_triggers(
    event: str,
    fired: Sequence[tuple[str, Trigger]],
    selects: Callable[[Trigger], bool],
    error: Exception,
) -> None:
    span = current_span()
    for name, trigger in fired:
        if selects(trigger):
            span.event(event, {AttributeKey.TRIGGER: name, AttributeKey.ERROR_MESSAGE: str(error)})


def _note_test_changes_failed(error: TreeFailed) -> None:
    current_span().event(
        SpanEventName.TRIGGER_TEST_CHANGES_FAILED, {AttributeKey.ERROR_MESSAGE: str(error)}
    )


def _is_bundle_guarded(trigger: Trigger) -> bool:
    return BUNDLE_PRESENT in trigger.guards


def _added(
    board: TaskBoard, task: TaskSpec, name: str, trigger: Trigger, queued_as: QueuedAs
) -> str:
    if trigger.draft:
        return board.add_draft(task, None, name, queued_as)
    return board.add_triggered(task, name, queued_as)
