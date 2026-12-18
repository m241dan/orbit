"""The task list: plain state the session publishes as snapshots."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any

from orbit.agent.domain.endings import INTERRUPTED, gave_up
from orbit.agent.domain.records import renumbered
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.task_rows import TaskRow, TaskRows
from orbit.agent.domain.task_times import requeue_times, retime
from orbit.agent.domain.tool_arguments import read_optional_text, read_text
from orbit.protocol import (
    ACTIVE_STATUSES,
    BUSY,
    CUT_SHORT_STATUSES,
    ENDED_FOR_GOOD_STATUSES,
    INVALID,
    MANUAL_ORIGIN,
    PLANNER_ORIGIN,
    QUEUED_STATUSES,
    REVIEW_ORIGIN,
    STILL_TO_RUN_STATUSES,
    UNKNOWN,
    UNSETTLED_STATUSES,
    FindingState,
    MergeResult,
    QueuedAs,
    TaskOrigin,
    TaskSpec,
    TaskState,
    TaskStatus,
    Usage,
    edit_refusal,
    extract_title,
)

# Statuses a run leaves alone; any other task is worth (another) run.
LEFT_BY_RUN_STATUSES: frozenset[TaskStatus] = (
    ACTIVE_STATUSES | frozenset[TaskStatus]({"draft"}) | ENDED_FOR_GOOD_STATUSES
)

# Statuses of a task waiting to run: still to run, or cut short, which a run runs again.
WAITING_STATUSES: frozenset[TaskStatus] = STILL_TO_RUN_STATUSES - ACTIVE_STATUSES

# What clears a task's reason for ending badly.
_NO_REASON = {"reason": "", "reason_detail": ""}


def interrupted(tasks: Sequence[TaskState], now: datetime) -> tuple[tuple[TaskState, ...], int]:
    """``tasks`` as a crash leaves them, and how many changed: those that were running are
    cancelled, :data:`INTERRUPTED`, ending at ``now``, so the next run picks them up again."""
    left = tuple(
        _cancelled(state, now) if state.status in ACTIVE_STATUSES else state for state in tasks
    )
    return left, sum(state.status in ACTIVE_STATUSES for state in tasks)


def _cancelled(state: TaskState, now: datetime) -> TaskState:
    """``state`` cancelled at ``now`` by a crash, :data:`INTERRUPTED`."""
    update: dict[str, object] = {
        "status": "cancelled",
        "reason": INTERRUPTED,
        "reason_detail": "",
        **retime(state, "cancelled", now),
    }
    return state.model_copy(update=update)


def _in_roles(role: str, roles: Collection[str] | None, exclude: Collection[str]) -> bool:
    return role not in exclude and (roles is None or role in roles)


def _cut_short(state: TaskState) -> bool:
    return state.fixes is not None and state.status in CUT_SHORT_STATUSES


class TaskBoard:
    """Tasks in run order, each with a stable id, keeping track of the changes to them since
    they were last taken (:meth:`take_changes`)."""

    def __init__(self) -> None:
        self._tasks: list[TaskState] = []
        self._index: dict[str, int] = {}  # Task id -> where it is in ``_tasks``.
        self._last_id = 0
        # The ids of the tasks added or changed, of those moved in run order, and of those taken
        # off, since the changes were last taken; none taken off is touched or moved, and those
        # touched or moved are all on the board. A task both touched and moved is written.
        self._touched: set[str] = set()
        self._moved: set[str] = set()
        self._removed: set[str] = set()

    @property
    def tasks(self) -> tuple[TaskState, ...]:
        return tuple(self._tasks)

    @property
    def last_id(self) -> int:
        """The highest numeric id the board has handed out, or restored, tasks since removed
        included; 0 before any."""
        return self._last_id

    @property
    def pending(self) -> int:
        """How many tasks are pending, waiting to run."""
        return sum(state.status == "pending" for state in self._tasks)

    def take_changes(self) -> TaskRows:
        """The rows of the tasks added or changed, the new positions of those only moved in run
        order, and the ids of those taken off, since the changes were last taken, from now on
        taken."""
        changes = TaskRows(
            written={
                task_id: TaskRow(self._index[task_id], self._tasks[self._index[task_id]])
                for task_id in self._touched
            },
            moved={task_id: self._index[task_id] for task_id in self._moved - self._touched},
            removed=frozenset(self._removed),
        )
        self._touched, self._moved, self._removed = set(), set(), set()
        return changes

    def list_unsettled(self) -> tuple[TaskState, ...]:
        """The tasks yet to settle: pending, running or verifying, in run order."""
        return tuple(state for state in self._tasks if state.status in UNSETTLED_STATUSES)

    def restore(self, tasks: Sequence[TaskState], last_id: int = 0) -> None:
        """Replace the board's tasks with ``tasks``, in order; new ids carry on after the
        highest numeric one among them, or after ``last_id``, the highest handed out before,
        if that's higher."""
        self._replace_all(list(tasks))
        highest = max((int(state.id) for state in tasks if state.id.isdecimal()), default=0)
        self._last_id = max(highest, last_id)

    def add(self, task: TaskSpec, fixes: str | None = None) -> str:
        """Add a pending ``task`` at the end; returns its id.

        A task that ``fixes`` another goes right after it instead, and belongs where that
        one does: the same origin, review batch and round.
        """
        state = self._new(task, fixes=fixes)
        if fixes is None:
            self._insert(len(self._tasks), state)
            return state.id
        fixed = self.get(fixes)
        inherited = {"origin": fixed.origin, "batch": fixed.batch, "round": fixed.round}
        self._insert(self.position(fixes) + 1, state.model_copy(update=inherited))
        return state.id

    def add_first(self, task: TaskSpec, origin: TaskOrigin = MANUAL_ORIGIN) -> str:
        """Add a pending ``task`` at the front, to run next, from ``origin``, the user's unless
        given; returns its id."""
        state = self._new(task, origin=origin)
        self._insert(0, state)
        return state.id

    def add_suggestion(
        self, task: TaskSpec, batch: str, round: int, origin: TaskOrigin = REVIEW_ORIGIN
    ) -> str:
        """Add ``task``, suggested by the review behind ``batch``, at the end; returns its id."""
        state = self._new(task, origin=origin, batch=batch, round=round)
        self._insert(len(self._tasks), state)
        return state.id

    def add_suggestion_first(
        self, task: TaskSpec, batch: str, round: int, origin: TaskOrigin = REVIEW_ORIGIN
    ) -> str:
        """Add ``task``, suggested into ``batch``, at the front, to run next; returns its id."""
        state = self._new(task, origin=origin, batch=batch, round=round)
        self._insert(0, state)
        return state.id

    def add_suggestion_next(
        self, task: TaskSpec, batch: str, round: int, origin: TaskOrigin = REVIEW_ORIGIN
    ) -> str:
        """Add ``task``, suggested into ``batch``, next among the suggestions queued at the
        front: ahead of the first pending task or draft that isn't a review suggestion, or at the
        end without one; returns its id."""
        state = self._new(task, origin=origin, batch=batch, round=round)
        self._insert(self._past_queued_suggestions(), state)
        return state.id

    def _past_queued_suggestions(self) -> int:
        """Where the first pending task or draft that isn't a review suggestion, one without a
        batch, is in run order; the end if there's none."""
        return next(
            (
                index
                for index, state in enumerate(self._tasks)
                if state.status in QUEUED_STATUSES and state.batch is None
            ),
            len(self._tasks),
        )

    def edit(self, task_id: str, task: TaskSpec) -> None:
        """Replace a task and make it pending again, without a reason for how it last ended, or
        when. Raises ``Refused`` if it can't be: while it runs, or for a task orbit queued as a
        review, whose batch is spent."""
        current = self.get(task_id)
        refusal = edit_refusal(current)
        if refusal is not None:
            raise Refused(refusal.code, refusal.message)
        fresh: dict[str, object] = {
            "task": task,
            "status": "pending",
            "attempt": 0,
            "max_attempts": 0,
            "edited": False,
        }
        fresh |= {**_NO_REASON, **requeue_times(current)}
        self._put(self.position(task_id), current.model_copy(update=fresh))

    def move_records(self, moves: Mapping[str, str]) -> None:
        """Name each record ``moves`` maps by its new path in every task that hasn't completed,
        leaving its status as it is; a completed task's prompt is history."""
        for index, state in enumerate(self._tasks):
            prompt = renumbered(state.task.prompt, moves)
            if state.status != "completed" and prompt != state.task.prompt:
                task = state.task.model_copy(update={"prompt": prompt})
                self._put(index, state.model_copy(update={"task": task}))

    def get(self, task_id: str) -> TaskState:
        return self._tasks[self.position(task_id)]

    def position(self, task_id: str) -> int:
        """Where task ``task_id`` is in run order. Raises ``Refused`` if there's no such task."""
        index = self._index.get(task_id)
        if index is None:
            raise Refused(UNKNOWN, f"No task with id {task_id!r}.")
        return index

    def set_status(self, task_id: str, status: TaskStatus, now: datetime) -> None:
        """Set task ``task_id``'s ``status`` at ``now``, timing it as :func:`retime` says; one
        running again loses its last reason."""
        update: dict[str, object] = {"status": status, **retime(self.get(task_id), status, now)}
        if status == "running":
            update |= _NO_REASON
        self._update(task_id, update)

    def set_prompt(self, task_id: str, prompt: str) -> None:
        """Reword task ``task_id`` as ``prompt``, leaving the rest of it as it is."""
        index = self.position(task_id)
        task = self._tasks[index].task.model_copy(update={"prompt": prompt})
        self._put(index, self._tasks[index].model_copy(update={"task": task}))

    def set_attempt(self, task_id: str, attempt: int, max_attempts: int) -> None:
        """Task ``task_id``'s agent has been asked for fix ``attempt`` of ``max_attempts``."""
        index = self.position(task_id)
        update = {"attempt": attempt, "max_attempts": max_attempts}
        self._put(index, self._tasks[index].model_copy(update=update))

    def note_merge(self, task_id: str, merge: MergeResult, commit: str | None = None) -> None:
        """Note ``merge``, what came of merging task ``task_id``'s work, as its latest, and
        ``commit``, the commit it landed as, if it made one; one made before stays otherwise."""
        landed = {} if commit is None else {"commit": commit}
        self._update(task_id, {"merge": merge, **landed})

    def set_reviewed(self, task_id: str, reviewed: tuple[str, ...]) -> None:
        """Note that task ``task_id``, a review, reviews the tasks ``reviewed``, by id."""
        self._update(task_id, {"reviewed": reviewed})

    def set_findings(self, task_id: str, findings: tuple[FindingState, ...]) -> None:
        """Note ``findings`` as those task ``task_id``, a review, reported, as they stand."""
        self._update(task_id, {"findings": findings})

    def add_usage(self, task_id: str, usage: Usage) -> None:
        """Count ``usage``, what a turn run for task ``task_id`` cost, towards its total."""
        index = self.position(task_id)
        total = self._tasks[index].usage + usage
        self._put(index, self._tasks[index].model_copy(update={"usage": total}))

    def finish(
        self, task_id: str, status: TaskStatus, now: datetime, reason: str = "", detail: str = ""
    ) -> None:
        """Record how task ``task_id`` ended, at ``now``, and why: ``reason`` in a line,
        ``detail`` in full. A completed fix also completes what it fixed."""
        timed = retime(self.get(task_id), status, now)
        self._update(
            task_id, {"status": status, "reason": reason, "reason_detail": detail, **timed}
        )
        if status == "completed":
            self.mark_fixed(task_id)

    def mark_fixed(self, task_id: str) -> None:
        """Task ``task_id`` passed verification, so the tasks it was fixing are completed too,
        without the reasons they failed.

        Walks up the chain of fixes, stopping at a task that's no longer on the board. Tasks
        that aren't unverified any more (say, edited since) stay as they are.
        """
        fixed = self.find(self.get(task_id).fixes)
        while fixed is not None:
            if fixed.status == "unverified":
                self._update(fixed.id, {"status": "completed"} | _NO_REASON)
            fixed = self.find(fixed.fixes)

    def list_fixed(self, state: TaskState) -> tuple[str, ...]:
        """The ids of task ``state`` and of the tasks it fixes, up the chain of fixes, stopping
        at a task that's no longer on the board."""
        fixed = self.find(state.fixes)
        return (state.id,) if fixed is None else (state.id, *self.list_fixed(fixed))

    def list_fixes(self, task_id: str) -> tuple[TaskState, ...]:
        """Task ``task_id``, if it's on the board, and every task fixing it, down the chain of
        fixes, in run order."""
        return tuple(state for state in self._tasks if task_id in self.list_fixed(state))

    def give_up_waiting(self, task_id: str, reason: str, now: datetime) -> tuple[str, ...]:
        """Give up task ``task_id`` and each fix of it waiting to run, pending or cut short, at
        ``now`` for ``reason``, so none runs again; returns their ids."""
        waiting = tuple(
            state.id for state in self.list_fixes(task_id) if state.status in WAITING_STATUSES
        )
        line, detail = gave_up(reason)
        for each in waiting:
            self.finish(each, "gave_up", now, line, detail)
        return waiting

    def find(self, task_id: str | None) -> TaskState | None:
        """Task ``task_id``, or None if there's no such task on the board."""
        index = None if task_id is None else self._index.get(task_id)
        return None if index is None else self._tasks[index]

    def next_runnable(
        self,
        skip: Collection[str] = (),
        roles: Collection[str] | None = None,
        exclude: Collection[str] = (),
        first: str | None = None,
    ) -> str | None:
        """The first runnable task not in ``skip``, if any: only in ``roles`` if given, and
        never in ``exclude``. A fix that ended in error or was cancelled comes first,
        before another task puts its work aside; then task ``first``, if given, while it's one of
        them; then the board's order."""
        runnable = self._list_runnable(skip, roles, exclude)
        cut_short = [state.id for state in runnable if _cut_short(state)]
        ids = [state.id for state in runnable]
        return next(iter(cut_short + [i for i in ids if i == first] + ids), None)

    def _list_runnable(
        self, skip: Collection[str], roles: Collection[str] | None, exclude: Collection[str]
    ) -> list[TaskState]:
        """The runnable tasks, in order, those not in ``LEFT_BY_RUN_STATUSES`` or ``skip``: only
        in ``roles`` if given, and never in ``exclude``."""
        return [
            state
            for state in self._tasks
            if state.status not in LEFT_BY_RUN_STATUSES
            and state.id not in skip
            and _in_roles(state.task.role, roles, exclude)
        ]

    def add_draft(
        self,
        task: TaskSpec,
        proposed_by: str | None,
        origin: TaskOrigin = PLANNER_ORIGIN,
        queued_as: QueuedAs = "task",
    ) -> str:
        """Add ``task``, which role ``proposed_by`` proposed (none for orbit itself), at the end
        as a draft from ``origin``, the planner unless given, queued as ``queued_as``, a plain
        task unless given; returns its id."""
        state = self._new(
            task, status="draft", origin=origin, proposed_by=proposed_by, queued_as=queued_as
        )
        self._insert(len(self._tasks), state)
        return state.id

    def drafts_of(self, role: str) -> tuple[TaskState, ...]:
        """The drafts ``role`` proposed, in list order."""
        return tuple(
            state for state in self._tasks if state.status == "draft" and state.proposed_by == role
        )

    def draft_of(self, task_id: str, role: str) -> TaskState:
        """Task ``task_id``, a draft ``role`` proposed. Raises ``Refused`` if there's no such
        task, ``role`` didn't propose it, or it isn't a draft any more."""
        state = self.get(task_id)
        if state.proposed_by != role:
            raise Refused(INVALID, f"Task {task_id} isn't one of your drafts.")
        if state.status != "draft":
            raise Refused(
                INVALID, f"Task {task_id} isn't a draft any more; the user accepted or edited it."
            )
        return state

    def edit_draft(self, task_id: str, task: TaskSpec, role: str) -> None:
        """Replace draft ``task_id``, which ``role`` proposed, with ``task``, keeping it a draft
        in its place with the skills it names, and mark it edited. Raises ``Refused`` as
        :meth:`draft_of` does."""
        state = self.draft_of(task_id, role)
        kept = task.model_copy(update={"skills": state.task.skills})
        edited = state.model_copy(update={"task": kept, "edited": True})
        self._put(self.position(task_id), edited)

    def remove_draft(self, task_id: str, role: str) -> None:
        """Take draft ``task_id``, which ``role`` proposed, off the list. Raises ``Refused`` as
        :meth:`draft_of` does."""
        self.draft_of(task_id, role)
        self._delete(self.position(task_id))

    def move_draft(self, task_id: str, before: str | None, role: str) -> None:
        """Move draft ``task_id``, which ``role`` proposed, right before ``before``, another of
        its drafts, or to the end without one. Raises ``Refused`` as :meth:`draft_of` does for
        either, or if ``before`` is ``task_id``."""
        state = self.draft_of(task_id, role)
        if before == task_id:
            raise Refused(INVALID, "A draft can't move before itself.")
        if before is not None:
            self.draft_of(before, role)
        self._delete(self.position(task_id))
        index = len(self._tasks) if before is None else self.position(before)
        self._insert(index, state)

    def accept(self, task_id: str) -> None:
        """Make draft ``task_id`` pending, no longer marked edited, its times as they were: a
        draft has none. Raises ``Refused`` if it isn't a draft."""
        if self.get(task_id).status != "draft":
            raise Refused(INVALID, f"Task {task_id!r} isn't a draft.")
        self._update(task_id, {"status": "pending", "edited": False})

    def remove(self, task_id: str) -> None:
        """Take ``task_id`` off the list. Raises ``Refused`` if it can't be.

        Its fixes take its place in the chain: they fix what it fixed, or become top-level
        tasks if it was one.
        """
        removed = self.get(task_id)
        if removed.status in ACTIVE_STATUSES:
            raise Refused(BUSY, f"Task {task_id!r} can't be removed while it runs.")
        self._delete(self.position(task_id))
        for index, state in enumerate(self._tasks):
            if state.fixes == task_id:
                self._put(index, state.model_copy(update={"fixes": removed.fixes}))

    def append(self, state: TaskState) -> str:
        """Add ``state``, a task from another board, at the end as it is but with the next id;
        returns that id."""
        new_id = self._next_id()
        self._insert(len(self._tasks), state.model_copy(update={"id": new_id}))
        return new_id

    def add_triggered(
        self, task: TaskSpec, trigger: TaskOrigin, queued_as: QueuedAs = "task"
    ) -> str:
        """Add ``task``, which the trigger named ``trigger`` queued as ``queued_as``, a plain
        task unless given, from that trigger, at the end; returns its id."""
        state = self._new(task, origin=trigger, queued_as=queued_as)
        self._insert(len(self._tasks), state)
        return state.id

    def _insert(self, index: int, state: TaskState) -> None:
        """Put ``state`` at ``index`` in run order, keeping the id lookup and the changes in
        step: at the end in constant time, elsewhere re-indexing the tasks after it, as the list
        shifts them."""
        self._tasks.insert(index, state)
        self._removed.discard(state.id)
        self._touched.add(state.id)
        if index == len(self._tasks) - 1:
            self._index[state.id] = index
            return
        self._reindex(index + 1)
        self._index[state.id] = index

    def _put(self, index: int, state: TaskState) -> None:
        """Make ``state``, a task's new state, the one at ``index``, noting it changed."""
        self._tasks[index] = state
        self._touched.add(state.id)

    def _delete(self, index: int) -> None:
        """Take the task at ``index`` out of run order, keeping the id lookup and the changes in
        step."""
        task_id = self._tasks.pop(index).id
        del self._index[task_id]
        self._touched.discard(task_id)
        self._moved.discard(task_id)
        self._removed.add(task_id)
        self._reindex(index)

    def _replace_all(self, tasks: list[TaskState]) -> None:
        """Make ``tasks`` the board's, in order, indexing them by id, noting the tasks it had
        that it doesn't any more as taken off and every task it has as written."""
        kept = {state.id for state in tasks}
        self._removed = (self._removed | self._index.keys()) - kept
        self._tasks = tasks
        self._index = {}
        self._reindex(0)
        self._touched, self._moved = kept, set()

    def _reindex(self, start: int) -> None:
        """Index by id the tasks from ``start`` on, whose places shifted, noting them moved."""
        shifted = [(state.id, index) for index, state in enumerate(self._tasks[start:], start)]
        self._index.update(shifted)
        self._moved.update(task_id for task_id, _ in shifted)

    def _update(self, task_id: str, update: Mapping[str, object]) -> None:
        """Change task ``task_id``'s fields as ``update`` says."""
        index = self.position(task_id)
        self._put(index, self._tasks[index].model_copy(update=update))

    def _new(self, task: TaskSpec, **fields: Any) -> TaskState:
        """A new task state for ``task``, with the next id."""
        return TaskState(id=self._next_id(), task=task, **fields)

    def _next_id(self) -> str:
        """Hand out the next id, one past the last."""
        self._last_id += 1
        return str(self._last_id)


def draft_line(state: TaskState) -> str:
    """``state``'s id and title, the first line of its prompt."""
    return f"{state.id} · {extract_title(state.task.prompt)}"


def draft_text(state: TaskState) -> str:
    """``state``'s id and title, then the rest of its prompt after a blank line, if there's
    more."""
    rest = state.task.prompt.lstrip().partition("\n")[2].strip("\n")
    return f"{draft_line(state)}\n\n{rest}" if rest else draft_line(state)


FINISHED: frozenset[TaskStatus] = frozenset({"completed", "unverified"})
"""Statuses of a task the task list's tools count as finished; every other is on page 1."""
FINISHED_PER_PAGE = 20
"""How many finished tasks each page of the task list shows."""
NO_PAGE = "page must be a whole number, 1 or more."
"""The error reply to a page of the task list that isn't one."""


def read_page_number(arguments: Mapping[str, Any]) -> int | ArgumentsRefused:
    """The page of the task list ``arguments`` ask for as ``page``, 1 unless given; refused with
    :data:`NO_PAGE` unless it's a whole number, 1 or more."""
    page = arguments.get("page", 1)
    if isinstance(page, int) and not isinstance(page, bool) and page >= 1:
        return page
    return ArgumentsRefused(NO_PAGE)


def read_task_id(arguments: Mapping[str, Any]) -> str:
    """The id of the task ``arguments`` name as ``task_id``; empty when they name none."""
    return read_text(arguments, "task_id")


def read_draft_move(arguments: Mapping[str, Any]) -> tuple[str, str | None]:
    """The id of the draft ``arguments`` move, as ``task_id``, and of the draft it goes before,
    as ``before``; none for that when it goes to the end."""
    return read_task_id(arguments), read_optional_text(arguments, "before")


def word_task_line(state: TaskState) -> str:
    """``state``'s line on the task list: its id, title, status, role and origin, then how it
    last ended, if it says, with that in full, if there's more."""
    ending = f"{state.reason}: {state.reason_detail}" if state.reason_detail else state.reason
    fields = (draft_line(state), state.status, state.task.role, state.origin, ending)
    return " · ".join(field for field in fields if field)


def word_task(state: TaskState) -> str:
    """``state``'s line on the task list, then its full prompt after a blank line."""
    return f"{word_task_line(state)}\n\n{state.task.prompt}"


def word_task_list_page(tasks: Sequence[TaskState], page: int) -> str:
    """Page ``page`` of the task list ``tasks``, in run order: on page 1, every unfinished task,
    in run order, then the newest finished; on later pages, the next older finished ones, newest
    first, as many each as :data:`FINISHED_PER_PAGE`. A footer names the page while any task has
    finished; a page past the last says how many there are."""
    if not tasks:
        return "No tasks yet."
    finished = _newest_finished(tasks)
    pages = -(-len(finished) // FINISHED_PER_PAGE)
    if page > max(pages, 1):
        return _word_page_past_end(pages)
    lines = "\n".join(word_task_line(state) for state in _list_page_tasks(tasks, finished, page))
    return f"{lines}\n\n{_word_footer(page, pages)}" if pages else lines


def _newest_finished(tasks: Sequence[TaskState]) -> tuple[TaskState, ...]:
    """The finished ones of ``tasks``, in run order, newest first."""
    return tuple(state for state in reversed(tasks) if state.status in FINISHED)


def _list_page_tasks(
    tasks: Sequence[TaskState], finished: Sequence[TaskState], page: int
) -> tuple[TaskState, ...]:
    """The tasks page ``page`` of ``tasks`` lists, given those ``finished``, newest first: the
    unfinished ones on page 1, in run order, then that page's finished ones."""
    start = (page - 1) * FINISHED_PER_PAGE
    unfinished = tuple(state for state in tasks if state.status not in FINISHED)
    return (*(unfinished if page == 1 else ()), *finished[start : start + FINISHED_PER_PAGE])


def _word_footer(page: int, pages: int) -> str:
    """The footer of page ``page`` of ``pages`` of finished tasks."""
    heading = f"Finished tasks: page {page} of {pages}"
    if page == pages:
        return f"{heading}."
    return f"{heading}; list_tasks(page={page + 1}) shows the next {FINISHED_PER_PAGE}."


def _word_page_past_end(pages: int) -> str:
    """The reply to a page past the last of ``pages`` of finished tasks."""
    if pages == 0:
        return "There are no finished tasks yet."
    if pages == 1:
        return "There is only 1 page of finished tasks."
    return f"There are only {pages} pages of finished tasks."
