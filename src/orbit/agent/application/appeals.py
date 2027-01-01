import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from orbit.agent.application.carried_proofs import (
    CarriedProofs,
    SessionCommands,
    collect_carried_proofs,
    list_copy_session_commands,
)
from orbit.agent.application.ports import (
    CoderTree,
    ReadFailed,
    Reply,
    SessionStore,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.spec_change import (
    CarriedSpec,
    find_copy_start,
    read_base_spec_copy,
    read_spec_folder,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.appeals import (
    NO_APPEALS_BOOK,
    NO_CHANGER,
    NO_PLANNER,
    NO_PROVER,
    WORK_REFS,
    AgreedChanges,
    Appeal,
    AppealAnswer,
    AppealBook,
    AppealRequest,
    RepairScope,
    SpecBase,
    add_answered_briefs,
    agree_repair,
    choose_removal,
    close_appeal,
    drop_appeal,
    find_agreed_changes,
    find_appeal,
    find_pending_appeal,
    find_repair,
    find_repair_scope,
    find_rerun_task,
    find_stale_work_refs,
    find_waiting_appeal,
    has_removal,
    list_copy_paths,
    list_task_appeals,
    list_test_proofs,
    name_work_ref,
    open_appeal,
    read_appeal,
    read_appeal_answer,
    refuse_answer,
    refuse_referral,
    refuse_repair,
    reopen_appeal,
    replace_appeal,
    start_repair,
    word_answer_reply,
    word_changed_notice,
    word_planner_appeal,
    word_referral_reply,
    word_removal_failed,
    word_removed_notice,
    word_repair_prompt,
    word_repair_reply,
    word_repair_unfinished,
    word_spec_unread,
    word_takeback_unsaved,
    word_test_unread,
    word_work_undropped,
)
from orbit.agent.domain.fix_chains import list_fixed_chain
from orbit.agent.domain.proofs import ProofsUnread, StoredProof
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.repairs import Referral, VariantChange, word_variant_unsaved
from orbit.agent.domain.spec_folder import choose_guarded_folder
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import shielded, waited_out
from orbit.protocol import Event, Notice
from orbit.tracing import AttributeKey, SpanEventName, current_span

QueueRepair = Callable[[str], Awaitable[str | None]]
"""Queue a prover task repairing an appeal's test with the prompt given, returning its id; none
when no prover can repair it."""

FindLens = Callable[[StoredProof], str | None]
"""The lens that raised the finding a proof proves, when it's known."""


@dataclass(frozen=True)
class AppealParts:
    """What the session's appeals work with: its ``tasks``, the ``store`` of its proofs, how to
    read the proofs a task carries, ``carried_proofs``, and the commands its session's proofs
    offer, ``session_commands``, the coder's ``tree``, if any, the spec folder as configured,
    ``spec_folder``, how to ``deliver`` a message to the planner, ``post`` a notice and save what
    ``changed``, whether a planner can answer, ``planner_ready``, how to ``queue_repair`` a
    prover task repairing a test, whether a prover can, ``prover_ready``, ``find_lens`` of a
    proof, and the commit a running task's own work starts on, ``work_start``,
    held work beneath it included, which Orbit's copy for the task starts from, else the base's
    tip, and which an appeal keeps from its opening for its answers' reads."""

    tasks: Tasks
    store: SessionStore
    carried_proofs: CarriedProofs
    session_commands: SessionCommands
    tree: CoderTree | None
    spec_folder: str | None
    deliver: Callable[[str], None]
    post: Callable[[Event], None]
    changed: Callable[[], Awaitable[None]]
    planner_ready: Callable[[], bool]
    queue_repair: QueueRepair
    prover_ready: Callable[[], bool]
    find_lens: FindLens
    work_start: Callable[[str], str | None]


@dataclass(frozen=True)
class _BaseSpec:
    tree: CoderTree
    commit: str
    folder: str
    listed: tuple[str, ...]


type _CopyRead = tuple[Mapping[str, str | None], Sequence[StoredProof]]
"""Orbit's copy of the spec folder for a task, its texts by path over the base's, and the proofs
it carries."""


class Appeals:
    """The session's appeals of spec tests: a coder's opened with :meth:`open`, the planner's
    answers taken with :meth:`answer` and the repairs a prover makes with :meth:`agree_repair`,
    each answer calling :attr:`resume` with the appeal's id to start the work lane again."""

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
        return list_fixed_chain(task_id, self._parts.tasks.board.find)

    def collect_agreed(self, task_ids: Collection[str]) -> dict[str, str | None]:
        """The changes to the spec folder the appeals of ``task_ids`` and the tasks they fix
        agreed."""
        chains = {chained for task_id in task_ids for chained in self._find_chain(task_id)}
        return find_agreed_changes(self._book.appeals, chains)

    def has_appeal(self, task_id: str) -> bool:
        return any(appeal.task == task_id for appeal in self._book.appeals)

    def has_removal(self, task_id: str) -> bool:
        return has_removal(self._book.appeals, task_id)

    def find_pending(self, task_id: str) -> Appeal | None:
        return find_pending_appeal(self._book.appeals, task_id)

    def find_repair(self, task_id: str) -> Appeal | None:
        """The appeal waiting for prover task ``task_id``'s repair."""
        return find_repair(self._book.appeals, task_id)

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
        if await self._collect_carried(task_id):
            return True
        try:
            base = await self._read_base(self._parts.work_start(task_id))
        except TreeFailed as error:
            current_span().event(
                SpanEventName.PROOFS_UNREAD, {AttributeKey.ERROR_MESSAGE: str(error)}
            )
            return False
        return base is not None and choose_guarded_folder(base.listed, base.folder, 0) is not None

    async def open(self, task_id: str, arguments: Mapping[str, Any]) -> Appeal | ArgumentsRefused:
        """Open the appeal task ``task_id``'s coder asks for with ``arguments``, saved and sent to
        the planner, or for a ``repair`` given a prover task; or why it's refused. Cancelled or
        failing before the planner is sent it or its repair is queued, the appeal is taken back out
        of the book, its number still used, the book saved again, shielded from the cancellation,
        and the original error raised; a failing re-save is recorded on the span. Once queued, a
        repair is saved even when the call is cancelled."""
        if not self._parts.planner_ready():
            return ArgumentsRefused(NO_PLANNER)
        start = self._parts.work_start(task_id)
        read = await self._read_request(task_id, start, arguments)
        if isinstance(read, ArgumentsRefused):
            return read
        request, base, copy = read
        number = self._book.last + 1
        lens = self._find_lens(request, copy[1])
        appeal = open_appeal(request, task_id, number, lens, start)
        self._book = AppealBook((*self._book.appeals, appeal), number)
        try:
            sent = await self._send(appeal, base, copy)
        except BaseException:
            await self._take_back(appeal)
            raise
        if sent is None:
            await self._take_back(appeal)
            return ArgumentsRefused(NO_PROVER)
        return sent

    async def _read_request(
        self, task_id: str, start: str | None, arguments: Mapping[str, Any]
    ) -> tuple[AppealRequest, _BaseSpec | None, _CopyRead] | ArgumentsRefused:
        proofs = await self._collect_carried(task_id)
        try:
            base, copy = await self._read_copy(task_id, start, proofs)
        except TreeFailed as error:
            return ArgumentsRefused(word_spec_unread(error))
        paths = () if base is None else list_copy_paths(base.folder, base.listed, copy)
        chain = self._find_chain(task_id)
        request = read_appeal(arguments, paths, list_task_appeals(self._book.appeals, chain))
        if isinstance(request, ArgumentsRefused):
            return request
        if request.kind == "repair" and not self._parts.prover_ready():
            return ArgumentsRefused(NO_PROVER)
        return request, base, (copy, proofs)

    def _find_lens(self, request: AppealRequest, proofs: Sequence[StoredProof]) -> str | None:
        held = list_test_proofs(proofs, request.test)
        return next((self._parts.find_lens(stored) for stored in held), None)

    async def _take_back(self, appeal: Appeal) -> None:
        kept = find_appeal(self._book.appeals, appeal.id)
        if kept is not None and kept.state != "open":
            return
        self._book = replace(self._book, appeals=drop_appeal(self._book.appeals, appeal.id))
        await self._save_taken_back(appeal)

    async def _save_taken_back(self, appeal: Appeal) -> None:
        try:
            await shielded(asyncio.ensure_future(self._parts.changed()))
        except Exception as error:
            current_span().error(word_takeback_unsaved(appeal, error), error)

    async def _send(self, appeal: Appeal, base: _BaseSpec | None, copy: _CopyRead) -> Appeal | None:
        texts, proofs = copy
        assert base is not None
        if appeal.kind == "repair":
            text = await _find_text(base, texts, appeal.test)
            scope = _find_repair_scope(appeal, proofs, base)
            return await shielded(asyncio.ensure_future(self._repair(appeal, text, scope, None)))
        await self._parts.changed()
        text = await _find_text(base, texts, appeal.test)
        self._parts.deliver(word_planner_appeal(appeal, text))
        return appeal

    async def _repair(
        self,
        appeal: Appeal,
        text: str,
        scope: RepairScope,
        answer: AppealAnswer | None,
    ) -> Appeal | None:
        """Queue a prover task repairing ``appeal``'s test, within ``scope``, as the
        planner's ``answer``, if any, asks, and save ``appeal`` waiting for it; none, the book as
        it was, when no prover can."""
        asked = appeal if answer is None else replace(appeal, verdict="change", note=answer.note)
        repairer = await self._parts.queue_repair(word_repair_prompt(asked, text, scope))
        if repairer is None:
            return None
        repairing = start_repair(appeal, repairer, answer)
        self._book = replace(self._book, appeals=replace_appeal(self._book.appeals, repairing))
        await self._parts.changed()
        return repairing

    async def _read_base(self, start: str | None) -> _BaseSpec | None:
        tree = self._parts.tree
        if tree is None:
            return None
        commit = await find_copy_start(tree, start)
        at = await read_spec_folder(tree, self._parts.spec_folder, commit)
        return _BaseSpec(tree, commit, at.folder, at.listed)

    async def _read_copy(
        self, task_id: str, start: str | None, proofs: Sequence[StoredProof]
    ) -> tuple[_BaseSpec | None, Mapping[str, str | None]]:
        """The spec folder at ``start``, the commit task ``task_id``'s work starts on, or else the
        base's tip, and Orbit's copy's texts over it for the task carrying ``proofs``; neither
        without a coder's tree. Raises :class:`TreeFailed` when git can't list or read the
        folder."""
        tree = self._parts.tree
        if tree is None:
            return None, {}
        commit = await find_copy_start(tree, start)
        session = await list_copy_session_commands(self._parts.session_commands, proofs)
        agreed = find_agreed_changes(self._book.appeals, self._find_chain(task_id))
        carried = CarriedSpec(proofs, session, agreed)
        copy = await read_base_spec_copy(tree, self._parts.spec_folder, commit, carried)
        return _BaseSpec(tree, commit, copy.folder, copy.listed), copy.files

    async def _read_held_copy(
        self, appeal: Appeal, proofs: Sequence[StoredProof]
    ) -> tuple[_BaseSpec, str]:
        base, texts = await self._read_copy(appeal.task, appeal.start, proofs)
        assert base is not None
        return base, await _find_text(base, texts, appeal.test)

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
        refusal = refuse_answer(self._book.appeals, answer, self._parts.tasks.board.find)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        appeal = find_appeal(self._book.appeals, answer.appeal)
        assert appeal is not None
        if answer.verdict == "change":
            return await self._ask_change(appeal, answer)
        try:
            agreed = await self._agree(appeal, answer)
        except (ReadFailed, StoreFailed, TreeFailed) as error:
            message = word_removal_failed(appeal, error)
            current_span().error(message, error)
            return Reply(message, is_error=True)
        answered = close_appeal(appeal, answer, agreed)
        return await self._close(answered, word_answer_reply(answered))

    async def _close(self, answered: Appeal, reply: str) -> Reply:
        self._book = replace(self._book, appeals=replace_appeal(self._book.appeals, answered))
        await self._parts.changed()
        _count_answer(answered)
        if answered.verdict == "remove":
            self._parts.post(Notice(message=word_removed_notice(answered)))
        if answered.verdict == "change":
            self._parts.post(Notice(message=word_changed_notice(answered)))
        await self.resume(answered.id)
        return Reply(reply)

    async def _ask_change(self, appeal: Appeal, answer: AppealAnswer) -> Reply:
        proofs = await self._collect_carried(appeal.task)
        try:
            base, text = await self._read_held_copy(appeal, proofs)
        except TreeFailed as error:
            return Reply(word_spec_unread(error), is_error=True)
        repair = self._repair(appeal, text, _find_repair_scope(appeal, proofs, base), answer)
        repairing = await shielded(asyncio.ensure_future(repair))
        if repairing is None:
            return Reply(NO_CHANGER, is_error=True)
        return Reply(word_answer_reply(repairing))

    async def agree_repair(
        self,
        task_id: str,
        appeal_id: str,
        agreed: AgreedChanges,
        note: str,
        variant: VariantChange | None,
    ) -> Reply:
        """Answer appeal ``appeal_id`` with the ``agreed`` change prover task ``task_id``'s repair
        made, Orbit having confirmed it, its proof's hidden ``variant`` changed first, if given,
        then delete the ref keeping the coder's work for the repair; refused when it no longer
        waits for that repair or its task is gone, or the variant can't be changed."""
        appeal = self.find_repair(task_id)
        refusal = refuse_repair(appeal, appeal_id, self._parts.tasks.board.find)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        assert appeal is not None
        if variant is not None:
            try:
                await self._change_variant(variant)
            except StoreFailed as error:
                return Reply(word_variant_unsaved(error), is_error=True)
        answered = agree_repair(appeal, agreed, note)
        reply = await self._close(answered, word_repair_reply(answered))
        await self._drop_work(name_work_ref(appeal.id))
        return reply

    async def _change_variant(self, variant: VariantChange) -> None:
        """Give the stored proof ``variant`` names its hidden variant, the old one deleted.
        Raises :class:`StoreFailed` when it can't be stored."""
        await self._parts.store.set_proof_hidden(variant.proof, variant.hidden)

    async def refer(self, task_id: str, referral: Referral) -> Reply:
        """Pass the ``repair`` appeal prover task ``task_id`` repairs to the planner for
        ``referral``'s reason, open again for its answer; refused for an appeal it doesn't repair
        or a change the planner asked for."""
        appeal = self.find_repair(task_id)
        refusal = refuse_repair(appeal, referral.appeal, self._parts.tasks.board.find)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        assert appeal is not None
        asked = refuse_referral(appeal)
        if asked is not None:
            return Reply(asked, is_error=True)
        await self._reopen(appeal, referral.reason)
        return Reply(word_referral_reply(appeal))

    async def end_repair(self, task_id: str, ending: str) -> None:
        """Pass the appeal prover task ``task_id`` still repairs, as it ended without an answer
        for ``ending``'s reason, to the planner, open again for its answer."""
        appeal = self.find_repair(task_id)
        if appeal is not None:
            await self._reopen(appeal, word_repair_unfinished(ending))

    async def _reopen(self, appeal: Appeal, referral: str) -> None:
        reopened = reopen_appeal(appeal)
        self._book = replace(self._book, appeals=replace_appeal(self._book.appeals, reopened))
        await self._parts.changed()
        proofs = await self._collect_carried(appeal.task)
        try:
            _, text = await self._read_held_copy(appeal, proofs)
        except TreeFailed as error:
            text = word_test_unread(error)
        self._parts.deliver(word_planner_appeal(reopened, text, referral))
        await self._drop_work(name_work_ref(appeal.id))

    async def drop_stale_work(self) -> None:
        """Delete the refs keeping work for no appeal that waits on a repair, such as those an
        earlier session left; git failing is recorded on the span."""
        tree = self._parts.tree
        if tree is None:
            return
        try:
            refs = await tree.list_work_refs()
        except TreeFailed as error:
            current_span().error(word_work_undropped(WORK_REFS, error), error)
            return
        for ref in find_stale_work_refs(self._book.appeals, refs):
            await self._drop_work(ref)

    async def _drop_work(self, ref: str) -> None:
        tree = self._parts.tree
        assert tree is not None
        try:
            await tree.drop_work(ref)
        except TreeFailed as error:
            current_span().error(word_work_undropped(ref, error), error)

    async def _agree(self, appeal: Appeal, answer: AppealAnswer) -> AgreedChanges:
        if answer.verdict != "remove":
            return {}
        base = await self._read_base(appeal.start)
        held = list_test_proofs(await self._read_held(appeal.task), appeal.test)
        await waited_out(self._retire(held))
        return choose_removal(appeal, () if base is None else base.listed)

    async def _collect_carried(self, task_id: str) -> tuple[StoredProof, ...]:
        return await collect_carried_proofs(self._parts.carried_proofs, task_id)

    async def _read_held(self, task_id: str) -> tuple[StoredProof, ...]:
        held = await self._parts.carried_proofs(task_id)
        if isinstance(held, ProofsUnread):
            raise ReadFailed(held.reason)
        return held

    async def _retire(self, held: Collection[StoredProof]) -> None:
        for stored in held:
            await self._parts.store.set_proof_state(stored.id, "retired")


def _count_answer(appeal: Appeal) -> None:
    current_span().event(
        SpanEventName.SPEC_APPEAL_ANSWERED,
        {
            AttributeKey.APPEAL_ID: appeal.id,
            AttributeKey.APPEAL_KIND: appeal.kind,
            AttributeKey.APPEAL_VERDICT: appeal.verdict or "",
            AttributeKey.APPEAL_ANSWERER: appeal.answered_by or "",
            AttributeKey.APPEAL_LENS: appeal.lens or "",
        },
    )


def _find_repair_scope(
    appeal: Appeal, proofs: Sequence[StoredProof], base: _BaseSpec
) -> RepairScope:
    return find_repair_scope(appeal.test, proofs, SpecBase(base.folder, base.listed))


async def _find_text(base: _BaseSpec, texts: Mapping[str, str | None], test: str) -> str:
    return texts.get(test) or await _read_text(base, test)


async def _read_text(base: _BaseSpec, test: str) -> str:
    try:
        return (await base.tree.read_blobs(base.commit, [test])).get(test, "")
    except TreeFailed as error:
        return word_test_unread(error)
