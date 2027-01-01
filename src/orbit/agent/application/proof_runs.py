from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from dataclasses import dataclass
from functools import partial
from typing import assert_never

from orbit.agent.application.carried_proofs import (
    ConfirmedProof,
    KeptPaths,
    SessionCommands,
    read_session_proofs,
)
from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.container_steps import (
    CheckoutSteps,
    RunEnv,
    SetUpCheckout,
    SetupUnpassed,
    SetUpWork,
    StepImages,
)
from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    FilesTooLarge,
    Publish,
    RunStep,
    SpecCopyFailed,
    StepRunner,
)
from orbit.agent.application.spec_change import read_folder_marker, read_spec_folder
from orbit.agent.application.verifier import convert_to_failure, convert_unpassed, retry_kills
from orbit.agent.domain.containers import MountMode
from orbit.agent.domain.memory import SeatedWork, choose_work_rank
from orbit.agent.domain.proofs import (
    HiddenVariant,
    Proof,
    ProofsUnread,
    name_proof_step,
    word_prover_proofs_unread,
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
    RuleCommands,
    RuleExamples,
    RunsUnstarted,
    SetupFailed,
    check_proof,
    check_rule_runs,
    check_test_ran,
    check_test_runs,
    find_hidden_files,
    find_rule_examples,
    list_attached_files,
    read_proof_files,
    refuse_folder_command,
    refuse_folder_run,
    refuse_proof_paths,
    refuse_proof_reuse,
    word_copy_size,
    word_hidden_refusal,
    word_proof_unstarted,
    word_variant_run_refusal,
)
from orbit.agent.domain.repairs import VariantPlace
from orbit.agent.domain.spec_folder import find_spec_commands
from orbit.agent.domain.step_images import StepImage, StepsRefused
from orbit.agent.domain.verification import StepOutcome, VerificationStep

PROOF_PREFIX = "proof-"
HIDDEN_PREFIX = "hidden-"
REPAIR_PREFIX = "repair-"
LANDED_PREFIX = "landed-"
REPAIR_RUN = "Repair run on the coder's work"
VARIANT_REPAIR_RUN = "Hidden variant run on the coder's work"

Hold = Callable[[], AbstractAsyncContextManager[None]]


@dataclass(frozen=True)
class _CheckedRead:
    spec_folder: str
    copy: Mapping[str, str | None]


@dataclass(frozen=True)
class _Holding:
    """Steps run holding ``hold`` throughout, each in a container sealed with ``variant`` when
    it's given."""

    hold: Hold
    variant: HiddenVariant | None = None


@dataclass(frozen=True)
class VariantWork:
    """The coder's work a repaired test's hidden variant runs on: a fresh checkout at ``commit``
    holding ``files``, the variant run by ``command``."""

    commit: str
    files: Mapping[str, str | None]
    command: tuple[str, ...]


@dataclass(frozen=True)
class Checkout:
    """A fresh checkout, by its ``name``, at ``commit``."""

    name: str
    commit: str


@dataclass(frozen=True)
class AskedCheckout:
    """A fresh checkout, by its ``name``, for runs agent task ``asker`` asked for, which borrow
    the memory ``asker``'s turn container holds."""

    name: str
    asker: str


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
    """Each proof's runs hold its containers' memory, then one slot, at ``seat`` from the
    project's setup to the last run; ``spec_folder`` is the configured one."""

    tree: CoderTree
    checkouts: Checkouts
    run_step: StepRunner
    publish: Publish
    seat: CheckSeat
    images: StepImages
    kept_paths: KeptPaths
    session_commands: SessionCommands
    spec_folder: str | None


def name_proof_checkout(task_id: str) -> str:
    return f"{PROOF_PREFIX}{task_id}"


def name_hidden_checkout(task_id: str) -> str:
    return f"{HIDDEN_PREFIX}{task_id}"


def name_repair_checkout(task_id: str) -> str:
    return f"{REPAIR_PREFIX}{task_id}"


def name_landed_checkout(commit: str) -> str:
    return f"{LANDED_PREFIX}{commit}"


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
        folder command against the session's other proofs and the marker at ``commit``, then, only
        if they pass, its files read from the copy at ``copy_root`` and no others, run it there,
        with its folder command after it, and judge its runs; a hidden variant then runs, as
        :meth:`run_variant` runs it, and must fail as the proof must. Raises :class:`TreeFailed`
        when git fails reading the copy or the commit."""
        read = await self._read_checked(commit, attachment, copy_root)
        if isinstance(read, ProofRefused):
            return read
        files = read_proof_files(attachment.files, read.copy)
        checkout = AskedCheckout(name_proof_checkout(task_id), task_id)
        verdict = await self._run(checkout, commit, files, attachment)
        if isinstance(verdict, ProofRefused):
            return verdict
        hidden = read_proof_files(find_hidden_files(attachment), read.copy)
        variant = HiddenVariant(attachment.finding, read.spec_folder, hidden)
        unfailed = await self.check_variant(task_id, commit, attachment.command, variant)
        if unfailed is not None:
            return unfailed
        return ConfirmedProof(attachment, commit, files, verdict.output, hidden)

    async def _read_checked(
        self, commit: str, attachment: ProofAttachment, copy_root: str
    ) -> _CheckedRead | ProofRefused:
        site = self._site
        spec_folder = (await read_spec_folder(site.tree, site.spec_folder, commit)).folder
        tracked = await site.tree.tracked_files(commit)
        misplaced = refuse_proof_paths(
            attachment, spec_folder, tracked
        ) or await self._check_against_others(attachment, spec_folder, commit)
        if misplaced is not None:
            return ProofRefused(misplaced)
        copy = await self.read_copy(copy_root, commit, list_attached_files(attachment))
        if isinstance(copy, ProofRefused):
            return copy
        refusal = check_proof(attachment, copy)
        return _CheckedRead(spec_folder, copy) if refusal is None else ProofRefused(refusal)

    async def check_variant(
        self, task_id: str, commit: str, command: tuple[str, ...], variant: HiddenVariant
    ) -> ProofRefused | None:
        """Why ``variant`` doesn't fail as a proof must at ``commit``, run by ``command`` as
        :meth:`run_variant` runs it; none when it does, or has no files."""
        if not variant.files:
            return None
        try:
            checkout = AskedCheckout(name_hidden_checkout(task_id), task_id)
            ran = await self.run_variant(checkout, commit, command, variant)
        except SpecCopyFailed as error:
            return ProofRefused(str(error))
        if isinstance(ran, ProofRefused):
            return ProofRefused(word_hidden_refusal(ran.reason))
        verdict = check_test_runs(command, ran.outcomes, commit)
        if isinstance(verdict, ProofRefused):
            return ProofRefused(word_hidden_refusal(verdict.reason))
        return None

    async def check_variant_ran(
        self, task_id: str, work: VariantWork, variant: HiddenVariant
    ) -> ProofRefused | None:
        """Why ``variant``, run once on the coder's ``work`` in a container sealed with it,
        doesn't pass or fail on an assertion, as a repaired test there must; none when it does."""
        try:
            checkout = AskedCheckout(name_hidden_checkout(task_id), task_id)
            step = VerificationStep(VARIANT_REPAIR_RUN, work.command)
            holding = self._hold_for(checkout.asker, variant)
            ran = _refuse_unstarted(
                await self._run_chosen(checkout.name, work.commit, work.files, (step,), holding)
            )
        except SpecCopyFailed as error:
            return ProofRefused(str(error))
        if isinstance(ran, ProofRefused):
            return ProofRefused(word_variant_run_refusal(ran.reason))
        verdict = check_test_ran(work.command, ran.outcomes[0])
        if isinstance(verdict, ProofRefused):
            return ProofRefused(word_variant_run_refusal(verdict.reason))
        return None

    async def read_variant_place(self, commit: str) -> VariantPlace | ProofRefused:
        """Where a repair's new hidden variant is judged at ``commit``: its spec folder, the files
        tracked there and the paths the session's proofs keep, or why they can't be read. Raises
        :class:`TreeFailed` when git fails reading the commit."""
        site = self._site
        spec_folder = (await read_spec_folder(site.tree, site.spec_folder, commit)).folder
        tracked = await site.tree.tracked_files(commit)
        kept = await read_session_proofs(site.kept_paths, word_prover_proofs_unread)
        if isinstance(kept, ProofsUnread):
            return ProofRefused(kept.reason)
        return VariantPlace(spec_folder, tracked, kept)

    async def run_variant(
        self, checkout: AskedCheckout, commit: str, command: tuple[str, ...], variant: HiddenVariant
    ) -> CheckoutRuns | ProofRefused:
        """Run ``command`` :data:`TEST_RUNS` times in a fresh ``checkout`` at ``commit``,
        after the project's setup, each run in a container sealed with ``variant``'s files, which
        are never written into the checkout. Raises :class:`SpecCopyFailed` when the variant's
        copy of the spec folder can't be written."""
        steps = tuple(
            VerificationStep(f"Hidden variant run {number} of {TEST_RUNS}", command)
            for number in range(1, TEST_RUNS + 1)
        )
        holding = self._hold_for(checkout.asker, variant)
        return _refuse_unstarted(await self._run_chosen(checkout.name, commit, {}, steps, holding))

    async def _check_against_others(
        self, attachment: ProofAttachment, spec_folder: str, commit: str
    ) -> str | None:
        site = self._site
        paths = await read_session_proofs(site.kept_paths, word_prover_proofs_unread)
        if isinstance(paths, ProofsUnread):
            return paths.reason
        offered = await read_session_proofs(site.session_commands, word_prover_proofs_unread)
        if isinstance(offered, ProofsUnread):
            return offered.reason
        marker = await read_folder_marker(site.tree, spec_folder, commit)
        known = find_spec_commands(marker.text, offered)
        return refuse_proof_reuse(list_attached_files(attachment), paths) or refuse_folder_command(
            attachment, spec_folder, known
        )

    async def _run(
        self,
        checkout: AskedCheckout,
        commit: str,
        files: Mapping[str, str],
        attachment: ProofAttachment,
    ) -> ProofVerdict:
        match attachment:
            case ProofByTest():
                return await self._run_test_proof(checkout, commit, files, attachment)
            case ProofByRule():
                return await self._run_rule_proof(checkout, commit, files, attachment)
            case unexpected:
                assert_never(unexpected)

    async def _run_test_proof(
        self,
        checkout: AskedCheckout,
        commit: str,
        files: Mapping[str, str],
        attachment: ProofByTest,
    ) -> ProofVerdict:
        command = attachment.command
        ran = await self.run_test(checkout, commit, files, command, attachment.folder_command)
        if isinstance(ran, ProofRefused):
            return ran
        verdict = check_test_runs(command, ran.outcomes[:TEST_RUNS], commit)
        return _check_folder_runs(verdict, attachment, ran.root, ran.outcomes[TEST_RUNS:], commit)

    async def _run_rule_proof(
        self,
        checkout: AskedCheckout,
        commit: str,
        files: Mapping[str, str],
        attachment: ProofByRule,
    ) -> ProofVerdict:
        examples = find_rule_examples(attachment.files)
        commands = RuleCommands(attachment.command, attachment.folder_command)
        rule = await self.run_rule(checkout, commit, files, commands, examples)
        if isinstance(rule, ProofRefused):
            return rule
        verdict = check_rule_runs(attachment.place, rule.root, rule.project, rule.flag, rule.accept)
        folder_runs = () if rule.folder is None else (rule.folder,)
        return _check_folder_runs(verdict, attachment, rule.root, folder_runs, commit)

    async def run_test(
        self,
        checkout: AskedCheckout,
        commit: str,
        files: Mapping[str, str | None],
        command: tuple[str, ...],
        folder_command: tuple[str, ...] | None = None,
    ) -> CheckoutRuns | ProofRefused:
        """Run the test's ``command`` :data:`TEST_RUNS` times, then its ``folder_command`` once,
        if given, in a fresh ``checkout`` at ``commit`` holding ``files``."""
        steps = tuple(
            VerificationStep(f"Proof run {number} of {TEST_RUNS}", command)
            for number in range(1, TEST_RUNS + 1)
        )
        ran = await self._run_chosen(
            checkout.name,
            commit,
            files,
            (*steps, *_build_folder_steps(folder_command)),
            self._hold_for(checkout.asker),
        )
        return _refuse_unstarted(ran)

    async def run_once(
        self,
        checkout: AskedCheckout,
        commit: str,
        files: Mapping[str, str | None],
        command: tuple[str, ...],
    ) -> CheckoutRuns | ProofRefused:
        """Run a test's ``command`` once in a fresh ``checkout`` at ``commit`` holding ``files``,
        after the project's setup."""
        step = VerificationStep(REPAIR_RUN, command)
        holding = self._hold_for(checkout.asker)
        ran = await self._run_chosen(checkout.name, commit, files, (step,), holding)
        return _refuse_unstarted(ran)

    async def run_landed(self, commit: str, proofs: Sequence[Proof]) -> CheckoutRuns | ProofRefused:
        """Run each landed proof of ``proofs``' command once, in order, every one however the
        others end, in one fresh checkout at ``commit``, whose spec folder holds them as they stand
        there, after the project's setup, holding its containers' memory and then one check slot
        throughout, borrowing from no agent. Raises
        :class:`TreeFailed` when git fails making the checkout."""
        steps = tuple(VerificationStep(name_proof_step(proof), proof.command) for proof in proofs)
        holding = _Holding(partial(self._site.seat.hold, choose_work_rank("proof")))
        ran = await self._run_chosen(name_landed_checkout(commit), commit, {}, steps, holding)
        return _refuse_unstarted(ran)

    async def read_copy(
        self, copy_root: str, commit: str, names: Sequence[str]
    ) -> Mapping[str, str | None] | ProofRefused:
        """The files among ``names`` the copy at ``copy_root`` changed since ``commit``, with their
        text; refused when they hold more than a proof may. Raises :class:`TreeFailed` when git
        fails reading the copy."""
        copy = await self._site.checkouts.read_files(copy_root, commit, names, MAX_PROOF_BYTES)
        if isinstance(copy, FilesTooLarge):
            return ProofRefused(word_copy_size(copy.size, "proof"))
        return copy.files

    async def run_held(
        self,
        image: StepImage,
        checkout: Checkout,
        files: Mapping[str, str],
        steps: tuple[VerificationStep, ...],
    ) -> CheckoutRuns | RunsUnstarted:
        """Run ``steps`` once each from ``image``, after the project's setup, in a fresh
        ``checkout`` holding ``files``, taking no check slot: the caller holds one throughout, and
        the image."""
        holding = _Holding(_hold_nothing)
        return await self._run_in_checkout(image, checkout, files, steps, holding)

    async def run_rule(
        self,
        checkout: AskedCheckout,
        commit: str,
        files: Mapping[str, str | None],
        commands: RuleCommands,
        examples: RuleExamples,
    ) -> RuleRuns | ProofRefused:
        """Run the rule's command of ``commands`` over the project and on each of its
        ``examples``, then its folder command once, if given, in a fresh ``checkout`` at
        ``commit`` holding ``files``."""
        command = commands.command
        steps = (
            VerificationStep("Rule over the project", command),
            VerificationStep("Rule on its flag example", (*command, examples.flag)),
            VerificationStep("Rule on its accept example", (*command, examples.accept)),
            *_build_folder_steps(commands.folder_command),
        )
        holding = self._hold_for(checkout.asker)
        ran = _refuse_unstarted(
            await self._run_chosen(checkout.name, commit, files, steps, holding)
        )
        if isinstance(ran, ProofRefused):
            return ran
        project, flagged, accepted, *folder = ran.outcomes
        return RuleRuns(ran.root, project, flagged, accepted, next(iter(folder), None))

    def _hold_for(self, asker: str, variant: HiddenVariant | None = None) -> _Holding:
        work: SeatedWork = "proof" if variant is None else "proof_variant"
        return _Holding(partial(self._site.seat.hold, choose_work_rank(work), asker), variant)

    async def _run_chosen(
        self,
        name: str,
        commit: str,
        files: Mapping[str, str | None],
        steps: tuple[VerificationStep, ...],
        holding: _Holding,
    ) -> CheckoutRuns | RunsUnstarted:
        images = self._site.images
        image = images.choose_image()
        with images.hold_image(image):
            return await self._run_in_checkout(image, Checkout(name, commit), files, steps, holding)

    async def _run_in_checkout(
        self,
        image: StepImage,
        checkout: Checkout,
        files: Mapping[str, str | None],
        steps: tuple[VerificationStep, ...],
        holding: _Holding,
    ) -> CheckoutRuns | RunsUnstarted:
        if isinstance(image, StepsRefused):
            return ImagesRefused(image.message)
        set_up = SetUpCheckout(image, checkout.commit, checkout.name, None, self._site.tree.setup)
        work = SetUpWork(
            self._make_runner,
            partial(_run_steps, steps, holding.variant, self._site.images),
            partial(self._enter_holding, files, holding),
        )
        ran = await self._site.images.run_set_up(set_up, work)
        if isinstance(ran, SetupUnpassed):
            return SetupFailed(convert_to_failure(convert_unpassed(ran.step, ran.outcome)).reason)
        return ran

    @asynccontextmanager
    async def _enter_holding(
        self, files: Mapping[str, str | None], holding: _Holding, root: str
    ) -> AsyncIterator[None]:
        await self._site.checkouts.write_files(root, files)
        async with holding.hold():
            yield

    def _make_runner(self, image: StepImage, mode: MountMode, env: RunEnv) -> RunStep:
        site = self._site
        runner = site.images.make_runner(site.run_step, image, mode, env)
        return retry_kills(runner, site.seat.alone, site.publish)


async def _run_steps(
    steps: tuple[VerificationStep, ...],
    variant: HiddenVariant | None,
    images: StepImages,
    checkout: CheckoutSteps,
) -> CheckoutRuns:
    root = checkout.root
    async with _enter_runner(images, checkout, variant) as runner:
        return CheckoutRuns(root, tuple([await runner(step, root) for step in steps]))


@asynccontextmanager
async def _enter_runner(
    images: StepImages, checkout: CheckoutSteps, variant: HiddenVariant | None
) -> AsyncIterator[RunStep]:
    if variant is None:
        yield checkout.make_runner(checkout.image)
        return
    async with images.enter_variant(checkout.image, checkout.root, variant) as sealed:
        yield checkout.make_runner(sealed)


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
    refusal = refuse_folder_run(attachment, root, folder_runs[0], commit)
    return verdict if refusal is None else ProofRefused(refusal)
