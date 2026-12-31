from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import assert_never

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.appeals import Appeals
from orbit.agent.application.carried_proofs import (
    read_copy_session_commands,
    read_session_proofs,
)
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import CoderTree, Reply, StoreFailed, TreeFailed
from orbit.agent.application.proof_runs import (
    AskedCheckout,
    ProofRuns,
    VariantWork,
    name_repair_checkout,
)
from orbit.agent.application.role_workspace import enter_review_place
from orbit.agent.application.spec_change import CarriedSpec, read_base_spec_copy
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.appeals import (
    NOTHING_TO_REPAIR,
    Appeal,
    SpecBase,
    has_repair_waiting,
    is_appealing_run_going,
    name_work_ref,
    refuse_repair,
    word_repair_ending,
)
from orbit.agent.domain.proofs import (
    HiddenVariant,
    OfferedCommand,
    ProofsUnread,
    StoredProof,
)
from orbit.agent.domain.proving import (
    TEST_RUNS,
    CopyFilesRefused,
    ProofRefused,
    ProofVerdict,
    RuleCommands,
    check_rule_examples,
    check_test_ran,
    check_test_runs,
    find_rule_examples,
    pick_copy_files,
)
from orbit.agent.domain.repairs import (
    RepairCopy,
    RepairRequest,
    RepairSubject,
    VariantChange,
    check_repair_texts,
    choose_repair_subject,
    choose_variant_change,
    refuse_repair_files,
    refuse_repair_variant,
    word_repair_proofs_unread,
    word_repair_unread,
    word_variant_dropped,
    word_variant_unsaved,
)
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.spec_folder import (
    select_copy_session_commands,
)
from orbit.agent.domain.tools import choose_prover_job
from orbit.agent.domain.trees import NotTaken
from orbit.protocol import PROVER


@dataclass(frozen=True)
class RepairSite:
    """What repairs work with: the session's ``appeals`` and ``tasks``, the ``desk`` its agents
    run through, the coder's ``tree``, the ``runs`` confirming a repair and the spec folder as
    configured, ``spec_folder``."""

    appeals: Appeals
    tasks: Tasks
    desk: AgentDesk
    tree: CoderTree
    runs: ProofRuns
    spec_folder: str | None


@dataclass(frozen=True)
class _Copy:
    """Orbit's copy of the spec folder for an appealing task: the folder at the commit it's read
    at, ``base``, the carried ``proofs``, and the files laid over the commit's with the command
    running each subfolder, ``spec``."""

    base: SpecBase
    proofs: tuple[StoredProof, ...]
    spec: RepairCopy


@dataclass(frozen=True)
class _VariantRun:
    """A repaired test's new hidden variant, its files ``hidden``, as it runs: in the spec
    ``folder``, on the coder's work at ``commit`` once its proof has landed."""

    commit: str
    folder: str
    hidden: Mapping[str, str]


type _Judged = tuple[dict[str, str], VariantChange | None]
"""A confirmed repair's new texts of the test's files, and the change it makes to the test's
proof's hidden variant, if any."""


@dataclass(frozen=True)
class _RepairPlace:
    """The ``commit`` of the work a repair's copy holds, and the copy's root, ``copy_root``."""

    commit: str
    copy_root: str


class AppealRepairs:
    """Runs the prover tasks repairing appealed tests, each in a writable copy at a commit holding
    the appealing coder's work so far, and confirms the repairs they hand in, running each in a
    fresh checkout, never in the prover's copy."""

    def __init__(self, site: RepairSite) -> None:
        self._site = site
        self._work_by_task: dict[str, str] = {}

    def is_repair(self, task_id: str) -> bool:
        return choose_prover_job(self._site.tasks.board.find(task_id)) == "repair"

    def is_waited_on(self) -> bool:
        """Whether an appeal waits on a repair task."""
        return has_repair_waiting(self._site.appeals.book.appeals)

    async def run(self, task_id: str) -> Outcome:
        """How repair task ``task_id``'s run through a new agent ended, started once the appealing
        task's run has ended, so the coder's work is kept whole, the refs keeping work for no
        waiting appeal dropped first; anything unexpected, such as git failing to keep the coder's
        work, escapes."""
        await self._wait_for_appealing_run(task_id)
        appeal = self._site.appeals.find_repair(task_id)
        if appeal is None:
            return Outcome("completed", reason=NOTHING_TO_REPAIR)
        await self._site.appeals.drop_stale_work()
        commit = await self._site.tree.save_work(name_work_ref(appeal.id))
        self._work_by_task[task_id] = commit
        try:
            return await self._run_at(task_id, appeal, commit)
        finally:
            self._work_by_task.pop(task_id, None)

    async def _wait_for_appealing_run(self, task_id: str) -> None:
        tasks = self._site.tasks
        while is_appealing_run_going(self._site.appeals.find_repair(task_id), tasks.board.find):
            await tasks.moved()

    async def _run_at(self, task_id: str, appeal: Appeal, commit: str) -> Outcome:
        desk = self._site.desk
        role = desk.agents.roles.get(PROVER)
        workspace: Workspace = "copy" if role is None else role.workspace
        async with enter_review_place(desk, workspace, commit) as place:
            await self._put_copy(place.root, appeal, commit)
            agent_run = AgentRun(task_id, self._site.tasks, None, desk)
            return await agent_run.run(NotTaken(), place.root, place=place)

    async def _put_copy(self, root: str, appeal: Appeal, commit: str) -> None:
        mounts = self._site.desk.agents.mounts
        session = await read_copy_session_commands(self._site.desk.session_commands)
        copy = await self._read_copy(appeal, commit, session)
        if mounts is not None and copy.spec.texts:
            await mounts.put_spec_files(root, copy.base.folder, copy.spec.texts)

    async def _read_copy(
        self, appeal: Appeal, commit: str, session: Sequence[OfferedCommand]
    ) -> _Copy:
        """Orbit's copy of the spec folder for ``appeal``'s task at ``commit``, the one its repair
        prover is given and its repair is judged against, with the commands the ``session``'s
        proofs offer. Raises :class:`TreeFailed` when git can't list or read the folder."""
        site = self._site
        proofs = await site.desk.collect_carried_proofs(appeal.task)
        agreed = site.appeals.collect_agreed((appeal.task,))
        carried = CarriedSpec(proofs, select_copy_session_commands(proofs, session), agreed)
        copy = await read_base_spec_copy(site.tree, site.spec_folder, commit, carried)
        return _Copy(
            SpecBase(copy.folder, copy.listed), proofs, RepairCopy(copy.files, copy.commands)
        )

    async def _read_judged_copy(
        self, appeal: Appeal, commit: str
    ) -> tuple[_Copy, Sequence[StoredProof] | ProofsUnread]:
        """Orbit's copy for ``appeal``'s task at ``commit``, as its repair is judged against it,
        and the session's proofs holding the appealed test, since a rule's command comes from
        them, or why they can't be read; the copy holds the task's own proofs' commands alone
        when the session's can't be read."""
        desk = self._site.desk
        holding = await read_session_proofs(
            partial(desk.path_proofs, appeal.test), word_repair_proofs_unread
        )
        session = await read_copy_session_commands(desk.session_commands)
        return await self._read_copy(appeal, commit, session), holding

    async def end(self, task_id: str) -> None:
        """Pass the appeal repair task ``task_id`` still repairs, as it ended without an answer,
        to the planner."""
        ending = word_repair_ending(self._site.tasks.board.find(task_id))
        await self._site.appeals.end_repair(task_id, ending)

    async def repair(self, task_id: str, request: RepairRequest, copy_root: str) -> Reply:
        """Confirm repair task ``task_id``'s repair, its files read from its copy at
        ``copy_root``, and answer its appeal with it; refused unless it repairs that appeal, the
        files are the appealed test's, and the new version passes Orbit's runs. A new hidden
        variant given with it replaces the test's proof's old one once both are confirmed; with
        none, or one refused, the old one is dropped."""
        found = self._find_repairing(task_id, request.appeal)
        if isinstance(found, str):
            return Reply(found, is_error=True)
        appeal, commit = found
        try:
            judged = await self._judge(task_id, appeal, request, _RepairPlace(commit, copy_root))
        except TreeFailed as error:
            return Reply(word_repair_unread(error), is_error=True)
        except StoreFailed as error:
            return Reply(word_variant_unsaved(error), is_error=True)
        if isinstance(judged, ProofRefused):
            return Reply(judged.reason, is_error=True)
        texts, variant = judged
        appeals = self._site.appeals
        return await appeals.agree_repair(task_id, request.appeal, texts, request.note, variant)

    def _find_repairing(self, task_id: str, appeal_id: str) -> tuple[Appeal, str] | str:
        """The appeal ``appeal_id`` repair task ``task_id`` repairs and the commit of the work its
        copy holds; or why its answer is refused."""
        appeal = self._site.appeals.find_repair(task_id)
        refusal = refuse_repair(appeal, appeal_id, self._site.tasks.board.find)
        if refusal is not None or appeal is None:
            return refusal or NOTHING_TO_REPAIR
        commit = self._work_by_task.get(task_id)
        return NOTHING_TO_REPAIR if commit is None else (appeal, commit)

    async def _judge(
        self, task_id: str, appeal: Appeal, request: RepairRequest, where: _RepairPlace
    ) -> _Judged | ProofRefused:
        commit = where.commit
        copy, session = await self._read_judged_copy(appeal, commit)
        subject = choose_repair_subject(appeal.test, copy.base, copy.proofs, copy.spec, session)
        if isinstance(subject, str):
            return ProofRefused(subject)
        read = await self._read_repair(request, subject, where)
        if isinstance(read, ProofRefused):
            return read
        texts, changed = read
        hidden = await self._read_variant(request.hidden, subject, changed, commit)
        if isinstance(hidden, ProofRefused):
            return await self._drop_variant(subject, hidden)
        verdict = await self._confirm(task_id, subject, texts, commit)
        if isinstance(verdict, ProofRefused):
            return verdict
        unfailed = await self._check_variant(
            task_id, subject, texts, _VariantRun(commit, copy.base.folder, hidden)
        )
        if unfailed is not None:
            return await self._drop_variant(subject, unfailed)
        return texts, choose_variant_change(subject, hidden)

    async def _read_repair(
        self, request: RepairRequest, subject: RepairSubject, where: _RepairPlace
    ) -> tuple[dict[str, str], Mapping[str, str | None]] | ProofRefused:
        """The new texts of ``request``'s files, and the copy's changed files among them and its
        variant's; refused for a file other than ``subject``'s or one the copy didn't change."""
        stray = refuse_repair_files(request.files, subject)
        if stray is not None:
            return ProofRefused(stray)
        names = (*request.files, *request.hidden)
        changed = await self._site.runs.read_copy(where.copy_root, where.commit, names)
        if isinstance(changed, ProofRefused):
            return changed
        texts = check_repair_texts(request.files, changed)
        return ProofRefused(texts) if isinstance(texts, str) else (texts, changed)

    async def _read_variant(
        self,
        hidden: tuple[str, ...],
        subject: RepairSubject,
        changed: Mapping[str, str | None],
        commit: str,
    ) -> dict[str, str] | ProofRefused:
        """The texts of the new hidden variant's files ``hidden``, read from the copy's
        ``changed`` files, refused as a new proof's variant is, its paths judged at ``commit``;
        none when no variant is given."""
        if not hidden:
            return {}
        place = await self._site.runs.read_variant_place(commit)
        if isinstance(place, ProofRefused):
            return place
        refusal = refuse_repair_variant(hidden, subject, place)
        if refusal is not None:
            return ProofRefused(refusal)
        picked = pick_copy_files(hidden, changed, "proof")
        return ProofRefused(picked.reason) if isinstance(picked, CopyFilesRefused) else picked

    async def _check_variant(
        self, task_id: str, subject: RepairSubject, texts: Mapping[str, str], run: _VariantRun
    ) -> ProofRefused | None:
        """Why the repaired test's new hidden variant doesn't run as its proof must: failing at
        the reviewed commit while the proof hasn't landed, and else passing or failing on an
        assertion on the coder's work; none when it does, or there's none."""
        proof = subject.proof
        if proof is None or not run.hidden:
            return None
        found = proof.proof
        variant = HiddenVariant(found.finding, run.folder, run.hidden, tuple(found.files))
        runs = self._site.runs
        if subject.commit is not None:
            return await runs.check_variant(task_id, subject.commit, subject.command, variant)
        work = VariantWork(run.commit, {**subject.texts, **texts}, subject.command)
        return await runs.check_variant_ran(task_id, work, variant)

    async def _drop_variant(self, subject: RepairSubject, refused: ProofRefused) -> ProofRefused:
        """``refused``, the repair's new hidden variant's refusal, once the test's proof's old
        variant is dropped, saying so when it had one. Raises :class:`StoreFailed` when the proof
        can't be changed."""
        dropped = choose_variant_change(subject, {})
        if dropped is None:
            return refused
        await self._site.appeals.change_variant(dropped)
        return ProofRefused(word_variant_dropped(refused.reason))

    async def _confirm(
        self, task_id: str, subject: RepairSubject, texts: Mapping[str, str], commit: str
    ) -> ProofVerdict:
        runs = self._site.runs
        checkout = AskedCheckout(name_repair_checkout(task_id), task_id)
        files = {**subject.texts, **texts}
        match subject.kind:
            case "rule":
                at = subject.commit or commit
                examples = find_rule_examples(subject.files)
                commands = RuleCommands(subject.command)
                rule = await runs.run_rule(checkout, at, files, commands, examples)
                if isinstance(rule, ProofRefused):
                    return rule
                return check_rule_examples(rule.flag, rule.accept)
            case "test":
                return await self._confirm_test(checkout, subject, files, commit)
            case unexpected:
                assert_never(unexpected)

    async def _confirm_test(
        self, checkout: AskedCheckout, subject: RepairSubject, files: Mapping[str, str], commit: str
    ) -> ProofVerdict:
        runs = self._site.runs
        if subject.commit is not None:
            ran = await runs.run_test(checkout, subject.commit, files, subject.command)
            if isinstance(ran, ProofRefused):
                return ran
            return check_test_runs(subject.command, ran.outcomes[:TEST_RUNS], subject.commit)
        once = await runs.run_once(checkout, commit, files, subject.command)
        if isinstance(once, ProofRefused):
            return once
        return check_test_ran(subject.command, once.outcomes[0])
