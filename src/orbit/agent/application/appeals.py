import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, replace
from typing import Any

from orbit.agent.application.carried_proofs import CarriedProofs, HeldProofs
from orbit.agent.application.ports import (
    CoderTree,
    ReadFailed,
    Reply,
    SessionStore,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.spec_change import read_spec_folder
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.appeals import (
    NO_APPEALS_BOOK,
    NO_PLANNER,
    AgreedChanges,
    Appeal,
    AppealAnswer,
    AppealBook,
    add_answered_briefs,
    choose_removal,
    close_appeal,
    drop_appeal,
    find_agreed_changes,
    find_answer_refusal,
    find_appeal,
    find_open_appeal,
    find_rerun_task,
    find_waiting_appeal,
    has_removal,
    list_copy_paths,
    list_task_appeals,
    list_test_proofs,
    list_unlanded_proofs,
    open_appeal,
    read_appeal,
    read_appeal_answer,
    replace_appeal,
    word_answer_reply,
    word_dismissal_reason,
    word_planner_appeal,
    word_removal_failed,
    word_removed_notice,
    word_spec_unread,
    word_takeback_unsaved,
    word_test_unread,
)
from orbit.agent.domain.proofs import StoredProof, find_carrying_tasks
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.spec_folder import choose_guarded_folder, collect_carried_files
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import shielded, waited_out
from orbit.protocol import Event, Notice
from orbit.tracing import SpanEventName, current_span

DismissFinding = Callable[[str, str, str], Awaitable[None]]
"""Dismiss the finding of a review's batch, given the batch, the finding's id and the reason, if
the review still holds it."""


@dataclass(frozen=True)
class AppealParts:
    """What the session's appeals work with: its ``tasks``, the ``store`` of its proofs, how to
    read the proofs a task carries, ``carried_proofs``, or ``held_proofs`` where a failed read must
    raise, the coder's ``tree``, if any, the spec folder as configured, ``spec_folder``, how to
    ``deliver`` a message to the planner, ``post`` a notice and save what ``changed``, whether a
    planner can answer, ``planner_ready``, and how to ``dismiss`` a finding."""

    tasks: Tasks
    store: SessionStore
    carried_proofs: CarriedProofs
    held_proofs: HeldProofs
    tree: CoderTree | None
    spec_folder: str | None
    deliver: Callable[[str], None]
    post: Callable[[Event], None]
    changed: Callable[[], Awaitable[None]]
    planner_ready: Callable[[], bool]
    dismiss: DismissFinding


@dataclass(frozen=True)
class _BaseSpec:
    tree: CoderTree
    commit: str
    folder: str
    listed: tuple[str, ...]


class Appeals:
    """The session's appeals of spec tests: a coder's opened with :meth:`open`, the planner's
    answers taken with :meth:`answer`, which calls :attr:`resume` with the appeal's id to start
    the work lane again."""

    def __init__(self, parts: AppealParts) -> None:
        self._parts = parts
        self._book = NO_APPEALS_BOOK
        self._answering = asyncio.Lock()
        self.resume: Callable[[str], Awaitable[None]] = ignore_awaited

    @property
    def book(self) -> AppealBook:
        return self._book

    def restore(self, book: AppealBook) -> None:
        self._book = book

    def _find_chain(self, task_id: str) -> tuple[str, ...]:
        return find_carrying_tasks(task_id, self._parts.tasks.board.find)

    def collect_agreed(self, task_ids: Collection[str]) -> dict[str, str | None]:
        """The changes to the spec folder the appeals of ``task_ids`` and the tasks they fix
        agreed."""
        chains = {chained for task_id in task_ids for chained in self._find_chain(task_id)}
        return find_agreed_changes(self._book.appeals, chains)

    def has_appeal(self, task_id: str) -> bool:
        return any(appeal.task == task_id for appeal in self._book.appeals)

    def has_removal(self, task_id: str) -> bool:
        return has_removal(self._book.appeals, task_id)

    def find_open(self, task_id: str) -> Appeal | None:
        return find_open_appeal(self._book.appeals, task_id)

    def find_waiting(self) -> Appeal | None:
        """The open appeal whose task waits, pending, for its answer."""
        return find_waiting_appeal(self._book.appeals, self._list_pending())

    def find_rerun_task(self) -> str | None:
        """The task of the latest answered appeal still pending, to carry on first."""
        return find_rerun_task(self._book.appeals, self._list_pending())

    def _list_pending(self) -> frozenset[str]:
        return frozenset(
            state.id for state in self._parts.tasks.board.tasks if state.status == "pending"
        )

    def add_brief(self, task_id: str, prompt: str) -> str:
        return add_answered_briefs(prompt, list_task_appeals(self._book.appeals, (task_id,)))

    async def is_offered(self, task_id: str) -> bool:
        """Whether a coder of task ``task_id`` may appeal: it carries proofs, or the base has the
        spec folder."""
        if await self._parts.carried_proofs(task_id):
            return True
        try:
            base = await self._read_base()
        except TreeFailed as error:
            current_span().event(SpanEventName.PROOFS_UNREAD, {"error": str(error)})
            return False
        return base is not None and choose_guarded_folder(base.listed, base.folder, 0) is not None

    async def open(self, task_id: str, arguments: Mapping[str, Any]) -> Appeal | ArgumentsRefused:
        """Open the appeal task ``task_id``'s coder asks for with ``arguments``, saved and sent to
        the planner; or why it's refused. Cancelled or failing before the planner is sent it, the
        appeal is taken back out of the book, its number still used, the book saved again, shielded
        from the cancellation, and the original error raised; a failing re-save is recorded on the
        span."""
        if not self._parts.planner_ready():
            return ArgumentsRefused(NO_PLANNER)
        proofs = await self._parts.carried_proofs(task_id)
        try:
            base = await self._read_base()
        except TreeFailed as error:
            return ArgumentsRefused(word_spec_unread(error))
        carried = collect_carried_files(proofs)
        chain = self._find_chain(task_id)
        copy = {**carried, **find_agreed_changes(self._book.appeals, chain)}
        paths = () if base is None else list_copy_paths(base.folder, base.listed, copy)
        request = read_appeal(arguments, paths, list_task_appeals(self._book.appeals, chain))
        if isinstance(request, ArgumentsRefused):
            return request
        number = self._book.last + 1
        appeal = open_appeal(request, task_id, number)
        self._book = AppealBook((*self._book.appeals, appeal), number)
        try:
            await self._send(appeal, base, carried)
        except BaseException:
            self._book = replace(self._book, appeals=drop_appeal(self._book.appeals, appeal.id))
            await self._save_taken_back(appeal)
            raise
        return appeal

    async def _save_taken_back(self, appeal: Appeal) -> None:
        try:
            await shielded(asyncio.ensure_future(self._parts.changed()))
        except Exception as error:
            current_span().error(word_takeback_unsaved(appeal, error), error)

    async def _send(
        self, appeal: Appeal, base: _BaseSpec | None, carried: Mapping[str, str]
    ) -> None:
        await self._parts.changed()
        assert base is not None
        text = carried.get(appeal.test) or await _read_text(base, appeal.test)
        self._parts.deliver(word_planner_appeal(appeal, text))

    async def _read_base(self) -> _BaseSpec | None:
        tree = self._parts.tree
        if tree is None:
            return None
        commit = await tree.base_commit()
        at = await read_spec_folder(tree, self._parts.spec_folder, commit)
        return _BaseSpec(tree, commit, at.folder, at.listed)

    async def answer(self, arguments: Mapping[str, Any]) -> Reply:
        """Answer an appeal as the planner's ``arguments`` say, one answer at a time; refused for an
        unknown or answered appeal or one whose task is gone, and left open when reading or retiring
        its proofs fails."""
        answer = read_appeal_answer(arguments)
        if isinstance(answer, ArgumentsRefused):
            return Reply(answer.text, is_error=True)
        async with self._answering:
            return await self._answer(answer)

    async def _answer(self, answer: AppealAnswer) -> Reply:
        refusal = find_answer_refusal(self._book.appeals, answer, self._parts.tasks.board.find)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        appeal = find_appeal(self._book.appeals, answer.appeal)
        assert appeal is not None
        try:
            agreed = await self._agree(appeal, answer)
        except (ReadFailed, StoreFailed, TreeFailed) as error:
            message = word_removal_failed(appeal, error)
            current_span().error(message, error)
            return Reply(message, is_error=True)
        answered = close_appeal(appeal, answer, agreed)
        self._book = replace(self._book, appeals=replace_appeal(self._book.appeals, answered))
        await self._parts.changed()
        if answered.verdict == "remove":
            self._parts.post(Notice(message=word_removed_notice(answered)))
        await self.resume(answered.id)
        return Reply(word_answer_reply(answered))

    async def _agree(self, appeal: Appeal, answer: AppealAnswer) -> AgreedChanges:
        if answer.verdict != "remove":
            return {}
        base = await self._read_base()
        held = list_test_proofs(await self._parts.held_proofs(appeal.task), appeal.test)
        unlanded = list_unlanded_proofs(held)
        reason = word_dismissal_reason(appeal.id, answer.note)
        await waited_out(self._retire(held, unlanded, reason))
        return choose_removal(appeal, () if base is None else base.listed)

    async def _retire(
        self, held: Collection[StoredProof], unlanded: Collection[StoredProof], reason: str
    ) -> None:
        for stored in held:
            await self._parts.store.set_proof_state(stored.id, "retired")
            if stored in unlanded:
                await self._parts.dismiss(stored.proof.batch, stored.proof.finding, reason)


async def _read_text(base: _BaseSpec, test: str) -> str:
    try:
        return (await base.tree.read_blobs(base.commit, [test])).get(test, "")
    except TreeFailed as error:
        return word_test_unread(error)
