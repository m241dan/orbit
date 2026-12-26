from collections.abc import AsyncIterator, Callable, Collection, Mapping
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    asynccontextmanager,
    nullcontext,
)
from dataclasses import dataclass, field
from typing import assert_never

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.container_steps import RunEnv, StepImages
from orbit.agent.application.failures import outcome
from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    FilesTooLarge,
    Publish,
    ReadFailed,
    RunStep,
    SessionStore,
    SpecCopyFailed,
    StepRunner,
    StoreFailed,
)
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.application.verifier import convert_to_failure, first_failure, retry_kills
from orbit.agent.domain.checks import setup_step
from orbit.agent.domain.containers import MountMode
from orbit.agent.domain.merge_pass import find_proven_filings
from orbit.agent.domain.proofs import (
    HiddenVariant,
    Proof,
    ProofFiling,
    find_marker_path,
    find_spec_folder,
    word_proofs_unread,
)
from orbit.agent.domain.proving import (
    FOLDER_RUN,
    MAX_PROOF_BYTES,
    TEST_RUNS,
    ImagesRefused,
    ProofAttachment,
    ProofByRule,
    ProofByTest,
    ProofRefused,
    ProofVerdict,
    RunsUnstarted,
    SetupFailed,
    check_folder_command,
    check_folder_run,
    check_proof,
    check_proof_paths,
    check_proof_reuse,
    check_rule_runs,
    check_test_runs,
    find_hidden_files,
    find_proof_place,
    find_rule_examples,
    list_attached_files,
    read_proof_files,
    word_hidden_refusal,
    word_proof_size,
    word_proof_unstarted,
)
from orbit.agent.domain.reviews import ReviewGroup
from orbit.agent.domain.spec_folder import find_spec_commands
from orbit.agent.domain.step_images import StepImage, StepsRefused
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.verification import StepOutcome, VerificationStep, trim_output
from orbit.execution.pending import PendingWrites

PROOF_PREFIX = "proof-"
HIDDEN_PREFIX = "hidden-"

Hold = Callable[[], AbstractAsyncContextManager[None]]


@dataclass(frozen=True)
class _Holding:
    """Steps run holding ``hold`` throughout, each in a container sealed with ``variant`` when
    it's given."""

    hold: Hold
    variant: HiddenVariant | None = None


@dataclass(frozen=True)
class CheckoutRuns:
    """The ``outcomes`` of steps run in the checkout at ``root``, the path they ran in inside
    their containers too."""

    root: str
    outcomes: tuple[StepOutcome, ...]


@dataclass(frozen=True)
class RuleRuns:
    """The rule's runs in the checkout at ``root``, and its folder command's run, ``folder``, if
    it gave one."""

    root: str
    project: StepOutcome
    flag: StepOutcome
    accept: StepOutcome
    folder: StepOutcome | None = None


@dataclass(frozen=True)
class ProofSite:
    """Each proof's runs hold one slot at ``seat`` from the project's setup to the last run,
    running a step the system killed again; a confirmed proof is saved to ``store`` with
    ``session_id``'s session and ``clock``'s time, a failed save halting the session at
    ``halt``; proofs sit in ``spec_folder``, as configured; the tasks whose proofs are being given
    them are named in ``carries``."""

    tree: CoderTree
    checkouts: Checkouts
    run_step: StepRunner
    publish: Publish
    seat: CheckSeat
    images: StepImages
    store: SessionStore
    halt: Halting
    clock: Clock
    session_id: Callable[[], str]
    spec_folder: str | None
    carries: PendingWrites[str]


@dataclass(frozen=True)
class ConfirmedProof:
    attachment: ProofAttachment
    commit: str
    files: Mapping[str, str]
    output: str
    hidden: Mapping[str, str] = field(default_factory=dict)


def name_proof_checkout(task_id: str) -> str:
    return f"{PROOF_PREFIX}{task_id}"


def name_hidden_checkout(task_id: str) -> str:
    return f"{HIDDEN_PREFIX}{task_id}"


class ProofRuns:
    """Proofs run only in a fresh checkout at the reviewed commit holding the proof's files, never
    in the prover's copy, and the checkout is dropped however the runs end, cancellation
    included."""

    def __init__(self, site: ProofSite) -> None:
        self._site = site

    async def confirm(
        self, task_id: str, commit: str, attachment: ProofAttachment, copy_root: str
    ) -> ConfirmedProof | ProofRefused:
        """Check ``attachment``'s paths against the files tracked at ``commit``, and its files and
        folder command against the session's other proofs and the base's marker, then, only if
        they pass, its files read from the copy at ``copy_root`` and no others, run it there, with
        its folder command after it, and judge its runs; a hidden variant then runs, as
        :meth:`run_variant` runs it, and must fail as the proof must. Raises :class:`TreeFailed`
        when git fails reading the copy, the commit or the base."""
        read = await self._read_checked(commit, attachment, copy_root)
        if isinstance(read, ProofRefused):
            return read
        spec_folder, changed = read
        files = read_proof_files(attachment.files, changed)
        verdict = await self._run(name_proof_checkout(task_id), commit, files, attachment)
        if isinstance(verdict, ProofRefused):
            return verdict
        hidden = read_proof_files(find_hidden_files(attachment), changed)
        variant = HiddenVariant(attachment.finding, spec_folder, hidden)
        unfailed = await self._check_variant(task_id, commit, attachment.command, variant)
        if unfailed is not None:
            return unfailed
        return ConfirmedProof(attachment, commit, files, verdict.output, hidden)

    async def _read_checked(
        self, commit: str, attachment: ProofAttachment, copy_root: str
    ) -> tuple[str, Mapping[str, str | None]] | ProofRefused:
        site = self._site
        tracked = await site.tree.tracked_files(commit)
        spec_folder = find_spec_folder(tracked, site.spec_folder)
        misplaced = check_proof_paths(
            attachment, spec_folder, tracked
        ) or await self._check_against_others(attachment, spec_folder)
        if misplaced is not None:
            return ProofRefused(misplaced)
        names = list_attached_files(attachment)
        copy = await site.checkouts.read_files(copy_root, commit, names, MAX_PROOF_BYTES)
        if isinstance(copy, FilesTooLarge):
            return ProofRefused(word_proof_size(copy.size))
        refusal = check_proof(attachment, copy.files)
        return (spec_folder, copy.files) if refusal is None else ProofRefused(refusal)

    async def _check_variant(
        self, task_id: str, commit: str, command: tuple[str, ...], variant: HiddenVariant
    ) -> ProofRefused | None:
        if not variant.files:
            return None
        try:
            ran = await self.run_variant(name_hidden_checkout(task_id), commit, command, variant)
        except SpecCopyFailed as error:
            return ProofRefused(str(error))
        if isinstance(ran, ProofRefused):
            return ProofRefused(word_hidden_refusal(ran.reason))
        verdict = check_test_runs(command, ran.outcomes, commit)
        if isinstance(verdict, ProofRefused):
            return ProofRefused(word_hidden_refusal(verdict.reason))
        return None

    async def run_variant(
        self, name: str, commit: str, command: tuple[str, ...], variant: HiddenVariant
    ) -> CheckoutRuns | ProofRefused:
        """Run ``command`` :data:`TEST_RUNS` times in a fresh checkout ``name`` at ``commit``,
        after the project's setup, each run in a container sealed with ``variant``'s files, which
        are never written into the checkout. Raises :class:`SpecCopyFailed` when the variant's
        copy of the spec folder can't be written."""
        steps = tuple(
            VerificationStep(f"Hidden variant run {number} of {TEST_RUNS}", command)
            for number in range(1, TEST_RUNS + 1)
        )
        holding = _Holding(self._site.seat.hold, variant)
        return _refuse_unstarted(await self._run_chosen(name, commit, {}, steps, holding))

    async def _check_against_others(
        self, attachment: ProofAttachment, spec_folder: str
    ) -> str | None:
        site = self._site
        try:
            proofs = await site.store.list_proofs(site.session_id())
        except ReadFailed as error:
            return word_proofs_unread(str(error))
        marker = find_marker_path(spec_folder)
        base = await site.tree.read_blobs(await site.tree.base_commit(), [marker])
        known = find_spec_commands(base.get(marker), proofs)
        return check_proof_reuse(list_attached_files(attachment), proofs) or check_folder_command(
            attachment, spec_folder, known
        )

    async def _run(
        self, name: str, commit: str, files: Mapping[str, str], attachment: ProofAttachment
    ) -> ProofVerdict:
        match attachment:
            case ProofByTest():
                return await self._run_test_proof(name, commit, files, attachment)
            case ProofByRule():
                return await self._run_rule_proof(name, commit, files, attachment)
            case unexpected:
                assert_never(unexpected)

    async def _run_test_proof(
        self, name: str, commit: str, files: Mapping[str, str], attachment: ProofByTest
    ) -> ProofVerdict:
        command = attachment.command
        ran = await self.run_test(name, commit, files, command, attachment.folder_command)
        if isinstance(ran, ProofRefused):
            return ran
        verdict = check_test_runs(command, ran.outcomes[:TEST_RUNS], commit)
        return _check_folder_runs(verdict, attachment, ran.root, ran.outcomes[TEST_RUNS:], commit)

    async def _run_rule_proof(
        self, name: str, commit: str, files: Mapping[str, str], attachment: ProofByRule
    ) -> ProofVerdict:
        examples = find_rule_examples(attachment.files)
        commands = (attachment.command, attachment.folder_command)
        rule = await self.run_rule(name, commit, files, commands, examples)
        if isinstance(rule, ProofRefused):
            return rule
        verdict = check_rule_runs(attachment.place, rule.root, rule.project, rule.flag, rule.accept)
        folder_runs = () if rule.folder is None else (rule.folder,)
        return _check_folder_runs(verdict, attachment, rule.root, folder_runs, commit)

    async def run_test(
        self,
        name: str,
        commit: str,
        files: Mapping[str, str],
        command: tuple[str, ...],
        folder_command: tuple[str, ...] | None = None,
    ) -> CheckoutRuns | ProofRefused:
        """Run the test's ``command`` :data:`TEST_RUNS` times, then its ``folder_command`` once,
        if given, in a fresh checkout at ``commit`` holding ``files``."""
        steps = tuple(
            VerificationStep(f"Proof run {number} of {TEST_RUNS}", command)
            for number in range(1, TEST_RUNS + 1)
        )
        ran = await self._run_chosen(
            name,
            commit,
            files,
            (*steps, *_build_folder_steps(folder_command)),
            _Holding(self._site.seat.hold),
        )
        return _refuse_unstarted(ran)

    async def run_held(
        self,
        image: StepImage,
        checkout: tuple[str, str],
        files: Mapping[str, str],
        steps: tuple[VerificationStep, ...],
    ) -> CheckoutRuns | RunsUnstarted:
        """Run ``steps`` once each from ``image``, after the project's setup, in a fresh checkout
        of ``checkout``, its name and then the commit, holding ``files``, taking no check slot:
        the caller holds one throughout, and the image."""
        name, commit = checkout
        holding = _Holding(_hold_nothing)
        return await self._run_in_checkout(image, (name, commit), files, steps, holding)

    async def run_rule(
        self,
        name: str,
        commit: str,
        files: Mapping[str, str],
        commands: tuple[tuple[str, ...], tuple[str, ...] | None],
        examples: tuple[str, str],
    ) -> RuleRuns | ProofRefused:
        """Run the rule's command of ``commands`` over the project and on each of its
        ``examples``, then its folder command once, if given, in a fresh checkout at ``commit``
        holding ``files``."""
        command, folder_command = commands
        flag, accept = examples
        steps = (
            VerificationStep("Rule over the project", command),
            VerificationStep("Rule on its flag example", (*command, flag)),
            VerificationStep("Rule on its accept example", (*command, accept)),
            *_build_folder_steps(folder_command),
        )
        ran = _refuse_unstarted(
            await self._run_chosen(name, commit, files, steps, _Holding(self._site.seat.hold))
        )
        if isinstance(ran, ProofRefused):
            return ran
        project, flagged, accepted, *folder = ran.outcomes
        return RuleRuns(ran.root, project, flagged, accepted, next(iter(folder), None))

    async def _run_chosen(
        self,
        name: str,
        commit: str,
        files: Mapping[str, str],
        steps: tuple[VerificationStep, ...],
        holding: _Holding,
    ) -> CheckoutRuns | RunsUnstarted:
        images = self._site.images
        image = images.choose_image()
        with images.hold_image(image):
            return await self._run_in_checkout(image, (name, commit), files, steps, holding)

    async def _run_in_checkout(
        self,
        image: StepImage,
        checkout: tuple[str, str],
        files: Mapping[str, str],
        steps: tuple[VerificationStep, ...],
        holding: _Holding,
    ) -> CheckoutRuns | RunsUnstarted:
        if isinstance(image, StepsRefused):
            return ImagesRefused(image.message)
        name, commit = checkout
        async with self._site.images.make_checkout(image, commit, name) as root:
            await self._site.checkouts.write_files(root, files)
            ran = await self._run_steps(image, root, steps, holding)
            return ran if isinstance(ran, SetupFailed) else CheckoutRuns(root, ran)

    async def _run_steps(
        self, image: StepImage, root: str, steps: tuple[VerificationStep, ...], holding: _Holding
    ) -> tuple[StepOutcome, ...] | SetupFailed:
        env = self._site.images.make_run_env()
        async with holding.hold():
            setup = self._site.tree.setup
            if setup is not None:
                set_up = self._make_runner(image, "writable", env)
                failure = await first_failure((setup_step(setup),), set_up, root)
                if failure is not None:
                    return SetupFailed(convert_to_failure(failure)[1])
            async with self._enter_runner(image, root, env, holding.variant) as runner:
                return tuple([await runner(step, root) for step in steps])

    @asynccontextmanager
    async def _enter_runner(
        self, image: StepImage, root: str, env: RunEnv, variant: HiddenVariant | None
    ) -> AsyncIterator[RunStep]:
        if variant is None:
            yield self._make_runner(image, "overlay", env)
            return
        async with self._site.images.enter_variant(image, root, variant) as sealed:
            yield self._make_runner(sealed, "overlay", env)

    def _make_runner(self, image: StepImage, mode: MountMode, env: RunEnv) -> RunStep:
        site = self._site
        runner = site.images.make_runner(site.run_step, image, mode, env)
        return retry_kills(runner, site.seat.alone, site.publish)

    async def keep(self, review: str, finding: str, confirmed: ConfirmedProof) -> bool:
        """Save ``confirmed``, the proof of ``finding`` in batch ``review``; returns whether it was
        saved, halting the session when it wasn't; nothing is saved while it's halted."""
        site = self._site
        attachment = confirmed.attachment
        proof = Proof(
            session_id=site.session_id(),
            review=review,
            finding=finding,
            commit=confirmed.commit,
            kind=attachment.kind,
            files=confirmed.files,
            command=attachment.command,
            place=find_proof_place(attachment),
            note=attachment.note,
            output=trim_output(confirmed.output),
            at=site.clock(),
            folder_command=attachment.folder_command,
            hidden=confirmed.hidden,
        )
        if site.halt.halted:
            return False
        try:
            await site.store.save_proof(proof)
        except StoreFailed as error:
            site.halt.fail(FailedWrite.PROOFS, error)
            return False
        return True

    def open_carry(self) -> AbstractContextManager[Callable[[str], None]]:
        """Open a carry of proofs, naming each task it gives proofs as it learns it, so a reader
        of that task's proofs waits until the carry closes."""
        return self._site.carries.open()

    async def give_task(self, review: str, findings: Collection[str], task_id: str) -> None:
        """Give the confirmed proofs of ``findings``, proven in batch ``review``, the task
        ``task_id`` filed to fix them, in one write, halting the session when the store fails;
        nothing is written while it's halted."""
        if not findings:
            return
        await written(
            self._site.halt, FailedWrite.PROOFS, lambda: self._give(review, findings, task_id)
        )

    async def give_filed(self, groups: Mapping[str, ReviewGroup]) -> None:
        """Give the proofs of each proven finding filed in ``groups``, by batch, the task it was
        filed to, as a restart may have come between filing it and giving its proofs the task;
        a failing write halts the session, and nothing is written while it's halted."""
        await written(self._site.halt, FailedWrite.PROOFS, lambda: self.give_proven_filings(groups))

    async def give_proven_filings(self, groups: Mapping[str, ReviewGroup]) -> StoreFailed | None:
        """Give the proofs of each proven finding filed in ``groups`` its task even though the
        session is halted, stopping at the first write that fails; returns its error."""
        filings = tuple(
            (batch, task_id, findings)
            for batch, group in groups.items()
            for task_id, findings in find_proven_filings(group).items()
        )
        with self.open_carry() as carry:
            for _, task_id, _ in filings:
                carry(task_id)
            for batch, task_id, findings in filings:
                error = await self._give(batch, findings, task_id)
                if error is not None:
                    return error
        return None

    async def _give(
        self, review: str, findings: Collection[str], task_id: str
    ) -> StoreFailed | None:
        site = self._site
        filing = ProofFiling(site.session_id(), review, tuple(findings), task_id)
        given = await outcome(site.store.give_proofs_task(filing))
        return given if isinstance(given, StoreFailed) else None

    def make_retry(self, groups: Callable[[], Mapping[str, ReviewGroup]]) -> ProofRetry:
        return ProofRetry(self, groups)


@dataclass(frozen=True)
class ProofRetry:
    """Resuming a halted session gives the proofs of the findings filed in ``groups``, read as it
    retries, their tasks."""

    runs: ProofRuns
    groups: Callable[[], Mapping[str, ReviewGroup]]

    @property
    def write(self) -> FailedWrite:
        return FailedWrite.PROOFS

    async def retry(self) -> StoreFailed | None:
        return await self.runs.give_proven_filings(self.groups())


def _refuse_unstarted(ran: CheckoutRuns | RunsUnstarted) -> CheckoutRuns | ProofRefused:
    if isinstance(ran, CheckoutRuns):
        return ran
    return ProofRefused(word_proof_unstarted(ran))


def _hold_nothing() -> AbstractAsyncContextManager[None]:
    return nullcontext()


def _build_folder_steps(folder_command: tuple[str, ...] | None) -> tuple[VerificationStep, ...]:
    return () if folder_command is None else (VerificationStep(FOLDER_RUN, folder_command),)


def _check_folder_runs(
    verdict: ProofVerdict,
    attachment: ProofAttachment,
    root: str,
    folder_runs: tuple[StepOutcome, ...],
    commit: str,
) -> ProofVerdict:
    if isinstance(verdict, ProofRefused) or not folder_runs:
        return verdict
    refusal = check_folder_run(attachment, root, folder_runs[0], commit)
    return verdict if refusal is None else ProofRefused(refusal)
