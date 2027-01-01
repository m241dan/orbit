from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any, Literal, assert_never

from orbit.agent.domain.endings import INTERRUPTED, gave_up
from orbit.agent.domain.fix_chains import list_fixed_from
from orbit.agent.domain.paging import (
    count_pages,
    cut_page,
    is_past_end,
    word_page_footer,
    word_page_past_end,
)
from orbit.agent.domain.proofs import has_landed_work
from orbit.agent.domain.records import renumbered
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.scenario_judging import is_retired_work
from orbit.agent.domain.suggestions import SuggestionPlacement, SuggestionPosition
from orbit.agent.domain.task_rows import TaskRow, TaskRows
from orbit.agent.domain.task_times import requeue_times, retime
from orbit.agent.domain.tool_arguments import read_optional_text, read_text
from orbit.agent.domain.tools import LIST_TASKS
from orbit.agent.domain.unchecked_work import is_left_unchecked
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
    ProvedFinding,
    QueuedAs,
    TaskListChanged,
    TaskOrigin,
    TaskSpec,
    TaskState,
    TaskStatus,
    Usage,
    edit_refusal,
    extract_title,
)

LEFT_BY_RUN_STATUSES: frozenset[TaskStatus] = (
    ACTIVE_STATUSES | frozenset[TaskStatus]({"draft"}) | ENDED_FOR_GOOD_STATUSES
)

WAITING_STATUSES: frozenset[TaskStatus] = STILL_TO_RUN_STATUSES - ACTIVE_STATUSES

_CLEARED_REASON = {"reason": "", "reason_detail": ""}

ChangeReader = Literal["saving", "publishing"]
"""Who takes the board's changes, each with its own record of them, so neither takes the
other's: the session's saving, and the publishing of the task list's changes."""

CHANGE_READERS: tuple[ChangeReader, ...] = ("saving", "publishing")


def interrupted(tasks: Sequence[TaskState], now: datetime) -> tuple[tuple[TaskState, ...], int]:
    """The tasks a crash leaves of ``tasks``, those running cancelled as :data:`INTERRUPTED`
    at ``now``, and how many those were."""
    left = tuple(
        _cancelled(state, now) if state.status in ACTIVE_STATUSES else state for state in tasks
    )
    return left, sum(state.status in ACTIVE_STATUSES for state in tasks)


def refuse_missing(task_id: str) -> Refused:
    return Refused(UNKNOWN, f"No task with id {task_id!r}.")


def _cancelled(state: TaskState, now: datetime) -> TaskState:
    update: dict[str, object] = {
        "status": "cancelled",
        "reason": INTERRUPTED,
        "reason_detail": "",
        **retime(state, "cancelled", now),
    }
    return state.model_copy(update=update)


def _in_roles(role: str, roles: Collection[str] | None, exclude: Collection[str]) -> bool:
    return role not in exclude and (roles is None or role in roles)


def _is_left_alone(state: TaskState) -> bool:
    return is_retired_work(state) or is_left_unchecked(state)


def _cut_short(state: TaskState) -> bool:
    return state.fixes is not None and state.status in CUT_SHORT_STATUSES


class _Changes:
    def __init__(self) -> None:
        self.touched: set[str] = set()
        self.moved: set[str] = set()
        self.removed: set[str] = set()

    def note_written(self, task_id: str) -> None:
        self.removed.discard(task_id)
        self.touched.add(task_id)

    def note_moved(self, task_ids: Iterable[str]) -> None:
        self.moved.update(task_ids)

    def note_removed(self, task_id: str) -> None:
        self.touched.discard(task_id)
        self.moved.discard(task_id)
        self.removed.add(task_id)

    def note_replaced(self, gone: set[str], kept: set[str]) -> None:
        self.removed = (self.removed | gone) - kept
        self.touched, self.moved = set(kept), set()

    def forget(self) -> None:
        self.touched, self.moved, self.removed = set(), set(), set()


class TaskBoard:
    def __init__(self) -> None:
        self._tasks: list[TaskState] = []
        self._position_by_id: dict[str, int] = {}
        self._last_id = 0
        self._changes = {reader: _Changes() for reader in CHANGE_READERS}

    @property
    def tasks(self) -> tuple[TaskState, ...]:
        return tuple(self._tasks)

    @property
    def last_id(self) -> int:
        """The highest id handed out or restored, removed tasks included; 0 before any."""
        return self._last_id

    @property
    def pending(self) -> int:
        return sum(state.status == "pending" for state in self._tasks)

    def take_changes(self, reader: ChangeReader = "saving") -> TaskRows:
        """The tasks added or changed, those only moved and those taken off since ``reader`` last
        took the changes, which starts its record afresh and leaves the other reader's as it
        is."""
        changes = self._changes[reader]
        rows = TaskRows(
            written={
                task_id: TaskRow(
                    self._position_by_id[task_id], self._tasks[self._position_by_id[task_id]]
                )
                for task_id in changes.touched
            },
            moved={
                task_id: self._position_by_id[task_id]
                for task_id in changes.moved - changes.touched
            },
            removed=frozenset(changes.removed),
        )
        changes.forget()
        return rows

    def take_list_change(self) -> TaskListChanged:
        """What changed in the list since this was last taken, the changed tasks in run order,
        with every task's id in run order; taken as the ``publishing`` reader's changes."""
        rows = self.take_changes("publishing")
        written = sorted(rows.written.values(), key=lambda row: row.position)
        return TaskListChanged(
            changed=tuple(row.state for row in written),
            removed=tuple(sorted(rows.removed)),
            order=tuple(state.id for state in self._tasks),
        )

    def list_unsettled(self) -> tuple[TaskState, ...]:
        return tuple(state for state in self._tasks if state.status in UNSETTLED_STATUSES)

    def restore(self, tasks: Sequence[TaskState], last_id: int = 0) -> None:
        """Replace the tasks with ``tasks``; new ids carry on past the highest of their ids and
        ``last_id``."""
        self._replace_all(list(tasks))
        highest = max((int(state.id) for state in tasks if state.id.isdecimal()), default=0)
        self._last_id = max(highest, last_id)

    def add(self, task: TaskSpec, fixes: str | None = None) -> str:
        """Add a pending ``task`` at the end, or right after the task it ``fixes``, with that one's
        origin, batch and round; returns its id."""
        state = self._new(task, fixes=fixes)
        if fixes is None:
            self._insert(len(self._tasks), state)
            return state.id
        fixed = self.get(fixes)
        inherited = {"origin": fixed.origin, "batch": fixed.batch, "round": fixed.round}
        self._insert(self.position(fixes) + 1, state.model_copy(update=inherited))
        return state.id

    def add_first(self, task: TaskSpec, origin: TaskOrigin = MANUAL_ORIGIN) -> str:
        state = self._new(task, origin=origin)
        self._insert(0, state)
        return state.id

    def add_suggestion(
        self,
        task: TaskSpec,
        batch: str,
        round: int,
        placement: SuggestionPlacement,
        origin: TaskOrigin = REVIEW_ORIGIN,
    ) -> str:
        """Add ``task`` in ``batch`` and ``round``, a draft or pending by the placement's mode, at
        its position: first, ahead of the first queued task that isn't a review suggestion
        (``next``, or at the end), or last; returns its id."""
        status: TaskStatus = "draft" if placement.mode == "draft" else "pending"
        state = self._new(task, status=status, origin=origin, batch=batch, round=round)
        self._insert(self._find_suggestion_index(placement.position), state)
        return state.id

    def _find_suggestion_index(self, position: SuggestionPosition) -> int:
        match position:
            case "first":
                return 0
            case "next":
                return self._past_queued_suggestions()
            case "last":
                return len(self._tasks)
            case _:
                assert_never(position)

    def _past_queued_suggestions(self) -> int:
        return next(
            (
                index
                for index, state in enumerate(self._tasks)
                if state.status in QUEUED_STATUSES and state.batch is None
            ),
            len(self._tasks),
        )

    def edit(self, task_id: str, task: TaskSpec) -> None:
        """Replace a task and make it pending again, without its last reason. Raises
        :class:`Refused` when :func:`edit_refusal` forbids it."""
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
        fresh |= {**_CLEARED_REASON, **requeue_times(current)}
        self._put(self.position(task_id), current.model_copy(update=fresh))

    def move_records(self, moves: Mapping[str, str]) -> None:
        for index, state in enumerate(self._tasks):
            prompt = renumbered(state.task.prompt, moves)
            if state.status != "completed" and prompt != state.task.prompt:
                task = state.task.model_copy(update={"prompt": prompt})
                self._put(index, state.model_copy(update={"task": task}))

    def get(self, task_id: str) -> TaskState:
        return self._tasks[self.position(task_id)]

    def position(self, task_id: str) -> int:
        """The place of task ``task_id`` in run order. Raises :class:`Refused` when there's no such
        task."""
        index = self._position_by_id.get(task_id)
        if index is None:
            raise refuse_missing(task_id)
        return index

    def set_status(self, task_id: str, status: TaskStatus, now: datetime) -> None:
        update: dict[str, object] = {"status": status, **retime(self.get(task_id), status, now)}
        if status == "running":
            update |= _CLEARED_REASON
        self._update(task_id, update)

    def set_prompt(self, task_id: str, prompt: str) -> None:
        index = self.position(task_id)
        task = self._tasks[index].task.model_copy(update={"prompt": prompt})
        self._put(index, self._tasks[index].model_copy(update={"task": task}))

    def set_attempt(self, task_id: str, attempt: int, max_attempts: int) -> None:
        index = self.position(task_id)
        update = {"attempt": attempt, "max_attempts": max_attempts}
        self._put(index, self._tasks[index].model_copy(update=update))

    def note_merge(self, task_id: str, merge: MergeResult, commit: str | None = None) -> None:
        landed = {} if commit is None else {"commit": commit}
        self._update(task_id, {"merge": merge, **landed})
        if commit is not None and self.get(task_id).status == "completed":
            self.mark_fixed(task_id)

    def set_batch(self, task_id: str, batch: str) -> None:
        self._update(task_id, {"batch": batch})

    def set_reviewed(self, task_id: str, reviewed: tuple[str, ...]) -> None:
        self._update(task_id, {"reviewed": reviewed})

    def set_findings(self, task_id: str, findings: tuple[FindingState, ...]) -> None:
        self._update(task_id, {"findings": findings})

    def add_usage(self, task_id: str, usage: Usage) -> None:
        index = self.position(task_id)
        total = self._tasks[index].usage + usage
        self._put(index, self._tasks[index].model_copy(update={"usage": total}))

    def finish(
        self, task_id: str, status: TaskStatus, now: datetime, reason: str = "", detail: str = ""
    ) -> None:
        timed = retime(self.get(task_id), status, now)
        self._update(
            task_id, {"status": status, "reason": reason, "reason_detail": detail, **timed}
        )
        if status == "completed":
            self.mark_fixed(task_id)

    def mark_fixed(self, task_id: str) -> None:
        landed = {"landed_fix": task_id} if has_landed_work(self.get(task_id)) else {}
        for fixed in self.list_fixed(self.get(task_id))[1:]:
            if update := _complete_fixed(self.get(fixed), landed):
                self._update(fixed, update)

    def list_fixed(self, state: TaskState) -> tuple[str, ...]:
        """The ids of ``state``, on the board or removed from it, and of the tasks it fixes, up
        the chain of fixes."""
        return list_fixed_from(state, self.find)

    def list_fixes(self, task_id: str) -> tuple[TaskState, ...]:
        """Task ``task_id``, if it's on the board, and every task fixing it, down the chain of
        fixes, in run order."""
        return tuple(state for state in self._tasks if task_id in self.list_fixed(state))

    def give_up_waiting(self, task_id: str, reason: str, now: datetime) -> tuple[str, ...]:
        waiting = tuple(
            state.id for state in self.list_fixes(task_id) if state.status in WAITING_STATUSES
        )
        line, detail = gave_up(reason)
        for each in waiting:
            self.finish(each, "gave_up", now, line, detail)
        return waiting

    def find(self, task_id: str | None) -> TaskState | None:
        index = None if task_id is None else self._position_by_id.get(task_id)
        return None if index is None else self._tasks[index]

    def next_runnable(
        self,
        skip: Collection[str] = (),
        roles: Collection[str] | None = None,
        exclude: Collection[str] = (),
        first: str | None = None,
    ) -> str | None:
        """The first runnable task not in ``skip``, in ``roles`` if given and never in
        ``exclude``: a cut-short fix first, then ``first``, then the board's order."""
        runnable = self._list_runnable(skip, roles, exclude)
        cut_short = [state.id for state in runnable if _cut_short(state)]
        ids = [state.id for state in runnable]
        return next(iter(cut_short + [i for i in ids if i == first] + ids), None)

    def _list_runnable(
        self, skip: Collection[str], roles: Collection[str] | None, exclude: Collection[str]
    ) -> list[TaskState]:
        return [
            state
            for state in self._tasks
            if state.status not in LEFT_BY_RUN_STATUSES
            and not _is_left_alone(state)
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
        state = self._new(
            task, status="draft", origin=origin, proposed_by=proposed_by, queued_as=queued_as
        )
        self._insert(len(self._tasks), state)
        return state.id

    def drafts_of(self, role: str) -> tuple[TaskState, ...]:
        return tuple(
            state for state in self._tasks if state.status == "draft" and state.proposed_by == role
        )

    def draft_of(self, task_id: str, role: str) -> TaskState:
        """Task ``task_id``, a draft ``role`` proposed. Raises :class:`Refused` when it isn't
        one."""
        state = self.get(task_id)
        if state.proposed_by != role:
            raise Refused(INVALID, f"Task {task_id} isn't one of your drafts.")
        if state.status != "draft":
            raise Refused(
                INVALID, f"Task {task_id} isn't a draft any more; the user accepted or edited it."
            )
        return state

    def edit_draft(self, task_id: str, task: TaskSpec, role: str) -> None:
        """Replace draft ``task_id`` with ``task``, keeping its skills, and mark it edited. Raises
        :class:`Refused` as :meth:`draft_of` does."""
        state = self.draft_of(task_id, role)
        kept = task.model_copy(update={"skills": state.task.skills})
        edited = state.model_copy(update={"task": kept, "edited": True})
        self._put(self.position(task_id), edited)

    def remove_draft(self, task_id: str, role: str) -> None:
        """Take draft ``task_id`` off the list. Raises :class:`Refused` as :meth:`draft_of` does."""
        self.draft_of(task_id, role)
        self._delete(self.position(task_id))

    def move_draft(self, task_id: str, before: str | None, role: str) -> None:
        """Move draft ``task_id`` right before draft ``before``, or to the end without one. Raises
        :class:`Refused` as :meth:`draft_of` does for either, or when ``before`` is ``task_id``."""
        state = self.draft_of(task_id, role)
        if before == task_id:
            raise Refused(INVALID, "A draft can't move before itself.")
        if before is not None:
            self.draft_of(before, role)
        self._delete(self.position(task_id))
        index = len(self._tasks) if before is None else self.position(before)
        self._insert(index, state)

    def accept(self, task_id: str) -> None:
        """Make draft ``task_id`` pending. Raises :class:`Refused` when it isn't a draft."""
        if self.get(task_id).status != "draft":
            raise Refused(INVALID, f"Task {task_id!r} isn't a draft.")
        self._update(task_id, {"status": "pending", "edited": False})

    def remove(self, task_id: str) -> None:
        """Take ``task_id`` off the list, its fixes fixing what it fixed. Raises :class:`Refused`
        while it runs."""
        removed = self.get(task_id)
        if removed.status in ACTIVE_STATUSES:
            raise Refused(BUSY, f"Task {task_id!r} can't be removed while it runs.")
        self._delete(self.position(task_id))
        for index, state in enumerate(self._tasks):
            if state.fixes == task_id:
                self._put(index, _skip_removed(state, removed))

    def append(self, state: TaskState) -> str:
        new_id = self._next_id()
        self._insert(len(self._tasks), state.model_copy(update={"id": new_id}))
        return new_id

    def add_triggered(
        self,
        task: TaskSpec,
        trigger: TaskOrigin,
        queued_as: QueuedAs = "task",
        scenarios: tuple[int, ...] = (),
    ) -> str:
        state = self._new(task, origin=trigger, queued_as=queued_as, scenarios=scenarios)
        self._insert(len(self._tasks), state)
        return state.id

    def link_scenario(self, task_id: str, scenario_id: int) -> None:
        """Add ``scenario_id`` to the scenarios task ``task_id`` works on, once. Raises
        :class:`Refused` when there's no such task."""
        linked = self.get(task_id).scenarios
        if scenario_id not in linked:
            self._update(task_id, {"scenarios": (*linked, scenario_id)})

    def set_proves(self, task_id: str, proves: ProvedFinding | None) -> None:
        self._update(task_id, {"proves": proves})

    def _insert(self, index: int, state: TaskState) -> None:
        self._tasks.insert(index, state)
        self._note_written(state.id)
        if index == len(self._tasks) - 1:
            self._position_by_id[state.id] = index
            return
        self._reindex(index + 1)
        self._position_by_id[state.id] = index

    def _put(self, index: int, state: TaskState) -> None:
        self._tasks[index] = state
        self._note_written(state.id)

    def _delete(self, index: int) -> None:
        task_id = self._tasks.pop(index).id
        del self._position_by_id[task_id]
        for changes in self._changes.values():
            changes.note_removed(task_id)
        self._reindex(index)

    def _replace_all(self, tasks: list[TaskState]) -> None:
        gone = set(self._position_by_id)
        kept = {state.id for state in tasks}
        self._tasks = tasks
        self._position_by_id = {}
        self._reindex(0)
        for changes in self._changes.values():
            changes.note_replaced(gone, kept)

    def _reindex(self, start: int) -> None:
        shifted = [(state.id, index) for index, state in enumerate(self._tasks[start:], start)]
        self._position_by_id.update(shifted)
        for changes in self._changes.values():
            changes.note_moved(task_id for task_id, _ in shifted)

    def _note_written(self, task_id: str) -> None:
        for changes in self._changes.values():
            changes.note_written(task_id)

    def _update(self, task_id: str, update: Mapping[str, object]) -> None:
        index = self.position(task_id)
        self._put(index, self._tasks[index].model_copy(update=update))

    def _new(self, task: TaskSpec, **fields: Any) -> TaskState:
        return TaskState(id=self._next_id(), task=task, **fields)

    def _next_id(self) -> str:
        self._last_id += 1
        return str(self._last_id)


def draft_line(state: TaskState) -> str:
    return f"{state.id} · {extract_title(state.task.prompt)}"


def draft_text(state: TaskState) -> str:
    rest = state.task.prompt.lstrip().partition("\n")[2].strip("\n")
    return f"{draft_line(state)}\n\n{rest}" if rest else draft_line(state)


FINISHED: frozenset[TaskStatus] = frozenset({"completed", "unverified"})
FINISHED_PER_PAGE = 20
FINISHED_HEADING = "Finished tasks"
FINISHED_THINGS = "finished tasks"


def read_task_id(arguments: Mapping[str, Any]) -> str:
    return read_text(arguments, "task_id")


def read_draft_move(arguments: Mapping[str, Any]) -> tuple[str, str | None]:
    return read_task_id(arguments), read_optional_text(arguments, "before")


def word_task_line(state: TaskState) -> str:
    ending = f"{state.reason}: {state.reason_detail}" if state.reason_detail else state.reason
    fields = (draft_line(state), state.status, state.task.role, state.origin, ending)
    return " · ".join(field for field in fields if field)


def word_task(state: TaskState) -> str:
    return f"{word_task_line(state)}\n\n{state.task.prompt}"


def word_task_list_page(tasks: Sequence[TaskState], page: int) -> str:
    """Page ``page`` of the task list: on page 1 every unfinished task, in run order, then the
    newest finished; on later pages the next older finished ones, newest first."""
    if not tasks:
        return "No tasks yet."
    finished = _newest_finished(tasks)
    pages = count_pages(len(finished), FINISHED_PER_PAGE)
    if is_past_end(page, pages):
        return word_page_past_end(FINISHED_THINGS, pages)
    lines = "\n".join(word_task_line(state) for state in _list_page_tasks(tasks, finished, page))
    return f"{lines}\n\n{_word_footer(page, pages)}" if pages else lines


def _newest_finished(tasks: Sequence[TaskState]) -> tuple[TaskState, ...]:
    return tuple(state for state in reversed(tasks) if state.status in FINISHED)


def _list_page_tasks(
    tasks: Sequence[TaskState], finished: Sequence[TaskState], page: int
) -> tuple[TaskState, ...]:
    unfinished = tuple(state for state in tasks if state.status not in FINISHED)
    return (*(unfinished if page == 1 else ()), *cut_page(finished, page, FINISHED_PER_PAGE))


def _word_footer(page: int, pages: int) -> str:
    next_call = f"{LIST_TASKS}(page={page + 1})"
    return word_page_footer(FINISHED_HEADING, page, pages, FINISHED_PER_PAGE, next_call)


def _complete_fixed(fixed: TaskState, landed: dict[str, str]) -> dict[str, str]:
    if fixed.status == "unverified":
        return {"status": "completed"} | _CLEARED_REASON | landed
    return landed if fixed.status == "completed" and not has_landed_work(fixed) else {}


def _skip_removed(state: TaskState, removed: TaskState) -> TaskState:
    fixes_removed = (*state.fixes_removed, removed.id, *removed.fixes_removed)
    return state.model_copy(update={"fixes": removed.fixes, "fixes_removed": fixes_removed})
