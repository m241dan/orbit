import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import TypeVar, assert_never, overload

from orbit.agent.application.agent_trace import traced_steps
from orbit.agent.application.carried_proofs import (
    SessionCommands,
    list_copy_session_commands,
    read_session_proofs,
)
from orbit.agent.application.check_slots import UNCAPPED, CheckSeat
from orbit.agent.application.container_steps import AddedVariables, StepImages, VariantSteps
from orbit.agent.application.ports import (
    ChangedPaths,
    CoderTree,
    OpenTreeFiles,
    Publish,
    ReadBundle,
    RunStep,
    StepRunner,
    TreeFailed,
    TreeFiles,
    WriteTree,
)
from orbit.agent.application.spec_change import (
    ComparedWork,
    judge_spec_change,
    read_spec_change,
    read_spec_folder,
)
from orbit.agent.application.spec_steps import SpecSteps
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.work_checks import read_no_work_checks
from orbit.agent.domain.added_checks import (
    NO_ADDED_CHECKS,
    WorkChecks,
    list_added_steps,
    refuse_unloadable,
)
from orbit.agent.domain.check_reuse import (
    Reuse,
    ReuseOutcome,
    ReuseStop,
    RunScope,
    count_reusable_steps,
    stop_for_proofs,
    stop_reuse,
    word_reuse,
)
from orbit.agent.domain.habitat_waits import MissingTool, find_missing_program
from orbit.agent.domain.memory import choose_work_rank
from orbit.agent.domain.proofs import (
    OfferedCommand,
    ProofsUnread,
    StoredProof,
    build_proof_steps,
    list_hidden_variants,
)
from orbit.agent.domain.self_check import (
    NO_LISTING,
    TaskWork,
    WorkUnlisted,
    compare_trees,
    list_task_work,
)
from orbit.agent.domain.spec_folder import (
    SPEC_FOLDER_STEP,
    SpecChange,
    SpecFixTrees,
    SpecTrees,
    SpecTreesChosen,
    SpecUnstarted,
    choose_guarded_folder,
    choose_spec_trees,
    find_chain_changes,
    word_claim_proofs_unread,
)
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.trees import (
    ComparedTrees,
    GitFailed,
    NotTaken,
    PathsChanged,
    Tree,
    TreePair,
)
from orbit.agent.domain.verification import (
    KILL_RETRIES,
    MAX_FALLBACK_FIXES,
    FixOfStep,
    FixOfUnknownStep,
    FixState,
    FixTarget,
    Killed,
    NotAFix,
    PickedSteps,
    StepFailed,
    StepFailure,
    StepKilled,
    StepOutcome,
    StepPassed,
    StepProgress,
    StepReport,
    VerificationStep,
    choose_changed_since,
    choose_compared_trees,
    choose_verified_as,
    find_comparable_trees,
    is_picking_by_changes,
    may_change_files,
    pick_steps,
    show_status,
    skip_reason,
    word_retry,
)
from orbit.execution import ignore_change
from orbit.protocol import (
    Notice,
    TaskSpec,
    VerificationChanged,
    VerificationFinished,
    VerificationResult,
    VerificationSkipped,
    VerificationStarted,
    has_bundle,
)
from orbit.tracing import (
    AttributeKey,
    Attributes,
    NoTelemetry,
    Span,
    SpanEventName,
    Telemetry,
    current_span,
)

T = TypeVar("T")

_NO_TELEMETRY = NoTelemetry()


OnStep = Callable[[int, StepReport], Awaitable[None]]
Alone = Callable[[], AbstractAsyncContextManager[None]]
"""Run a block holding a slot once no other check run holds one."""

TaskChecks = Callable[[], tuple[VerificationStep, ...]]

ReadWorkChecks = Callable[[str], Awaitable[WorkChecks]]
"""The checks the work in a directory adds or edits in its config, given the directory. Raises
:class:`TreeFailed` when git can't read the work's config."""

CheckFailsBefore = Callable[
    [str, str, str, Sequence[StoredProof], StepImage], Awaitable[StepFailure | None]
]
"""Why a task, by id, carrying the proofs given, whose work in a directory Orbit wrote as a tree,
given the directory and then the tree, goes back for its new tests, run from the image given, not
failing before its fix; none when they do, or the check is skipped, as when they can't start. The
caller holds a check slot and the image throughout."""

SPEC_UNLISTED = "git couldn't list the paths the work changed, to check its spec folder"
SPEC_UNSTARTED = (
    "orbit doesn't know the tree the task this fixes started from, to check its spec folder"
)


async def first_failure(
    steps: Iterable[VerificationStep],
    run_step: RunStep,
    root: str,
    on_step: OnStep | None = None,
) -> StepFailure | Killed | None:
    return convert_missing(await find_unpassed(steps, run_step, root, on_step))


async def find_unpassed(
    steps: Iterable[VerificationStep],
    run_step: RunStep,
    root: str,
    on_step: OnStep | None = None,
) -> StepFailure | Killed | MissingTool | None:
    ordered = tuple(steps)
    outcomes = await run_to_first_unpassed(ordered, run_step, root, on_step)
    return next(
        (
            _classify_unpassed(step, outcome)
            for step, outcome in zip(ordered, outcomes, strict=False)
            if not isinstance(outcome, StepPassed)
        ),
        None,
    )


async def run_every_step(
    steps: Sequence[VerificationStep],
    run_step: RunStep,
    root: str,
    on_step: OnStep | None = None,
) -> tuple[StepOutcome, ...]:
    """How each of ``steps`` came out, in order, each run whatever the ones before it did."""
    return tuple(
        [
            await _run_reported(number, step, run_step, root, on_step)
            for number, step in enumerate(steps)
        ]
    )


async def run_to_first_unpassed(
    steps: Sequence[VerificationStep],
    run_step: RunStep,
    root: str,
    on_step: OnStep | None = None,
) -> tuple[StepOutcome, ...]:
    """How each of ``steps`` came out, in order, up to and including the first that didn't
    pass."""

    async def run(step: VerificationStep, done: tuple[StepOutcome, ...]) -> StepOutcome:
        return await _run_reported(len(done), step, run_step, root, on_step)

    return await run_until_unpassed(steps, run, _keep_outcome)


def list_failures(
    steps: Sequence[VerificationStep], outcomes: Sequence[StepOutcome]
) -> tuple[StepFailure | Killed, ...]:
    """Each step of ``steps`` whose outcome, in ``outcomes`` in the same order, failed or was
    killed; steps past the last outcome didn't run."""
    return tuple(
        convert_missing(_classify_unpassed(step, outcome))
        for step, outcome in zip(steps, outcomes, strict=False)
        if not isinstance(outcome, StepPassed)
    )


async def _run_reported(
    number: int, step: VerificationStep, run_step: RunStep, root: str, on_step: OnStep | None
) -> StepOutcome:
    if on_step is not None:
        await on_step(number, "running")
    outcome = await run_step(step, root)
    if on_step is not None:
        await on_step(number, _report(outcome))
    return outcome


async def run_until_unpassed[R](
    steps: Sequence[VerificationStep],
    run: Callable[[VerificationStep, tuple[R, ...]], Awaitable[R]],
    outcome_of: Callable[[R], StepOutcome],
    done: tuple[R, ...] = (),
) -> tuple[R, ...]:
    """The results of running ``steps`` in order, each given the results before it, up to and
    including the first whose outcome isn't a pass."""
    if len(done) == len(steps):
        return done
    ran = (*done, await run(steps[len(done)], done))
    if not isinstance(outcome_of(ran[-1]), StepPassed):
        return ran
    return await run_until_unpassed(steps, run, outcome_of, ran)


def _keep_outcome(outcome: StepOutcome) -> StepOutcome:
    return outcome


def _report(outcome: StepOutcome) -> StepReport:
    if isinstance(outcome, StepPassed):
        return "passed"
    return "killed" if isinstance(outcome, StepKilled) else "failed"


def convert_unpassed(
    step: VerificationStep, outcome: StepFailed | StepKilled
) -> StepFailure | Killed:
    return convert_missing(_classify_unpassed(step, outcome))


def _classify_unpassed(
    step: VerificationStep, outcome: StepFailed | StepKilled
) -> StepFailure | Killed | MissingTool:
    if isinstance(outcome, StepKilled):
        return Killed(step)
    program = find_missing_program(outcome, step.command)
    return (
        StepFailure(step, outcome.output)
        if program is None
        else MissingTool(step, program, outcome.output)
    )


@overload
def convert_missing(found: StepFailure | MissingTool) -> StepFailure: ...


@overload
def convert_missing(found: StepFailure | Killed | MissingTool) -> StepFailure | Killed: ...


@overload
def convert_missing(
    found: StepFailure | Killed | MissingTool | None,
) -> StepFailure | Killed | None: ...


def convert_missing(
    found: StepFailure | Killed | MissingTool | None,
) -> StepFailure | Killed | None:
    if isinstance(found, MissingTool):
        return StepFailure(found.step, found.output)
    return found


@overload
def convert_to_failure(found: StepFailure | Killed) -> StepFailure: ...


@overload
def convert_to_failure(found: StepFailure | Killed | None) -> StepFailure | None: ...


def convert_to_failure(found: StepFailure | Killed | None) -> StepFailure | None:
    if isinstance(found, Killed):
        return StepFailure(found.step, found.reason)
    return found


def retry_kills(run_step: RunStep, alone: Alone, publish: Publish) -> RunStep:
    """``run_step``, running a step the system killed again, up to :data:`KILL_RETRIES` times, each
    once no other check run holds a slot; a step killed every time comes out killed."""

    async def rerun(
        step: VerificationStep, root: str, outcome: StepOutcome, retry: int
    ) -> StepOutcome:
        if not isinstance(outcome, StepKilled) or retry > KILL_RETRIES:
            return outcome
        await publish(Notice(message=word_retry(step, retry)))
        async with alone():
            again = await run_step(step, root)
        return await rerun(step, root, again, retry + 1)

    async def run(step: VerificationStep, root: str) -> StepOutcome:
        return await rerun(step, root, await run_step(step, root), 1)

    return run


@dataclass(frozen=True)
class CheckedStep:
    outcome: StepOutcome
    tree_before: Tree
    tree_after: Tree
    scope: RunScope = "full"


@dataclass(frozen=True)
class PassRun:
    steps: tuple[VerificationStep, ...]
    checked: tuple[CheckedStep, ...]

    @property
    def outcomes(self) -> tuple[StepOutcome, ...]:
        return tuple(checked.outcome for checked in self.checked)


@dataclass(frozen=True)
class StepContext:
    """The request a step's span records under, and the image it runs in, the current one
    when ``None``."""

    request: Span | None = None
    image: StepImage | None = None


NO_CONTEXT = StepContext()


@dataclass(frozen=True)
class StepStart:
    """The tree a step runs from, and the tree its container narrows to changes since, when
    given."""

    tree_before: Tree
    changed_since: str | None = None


def _find_scope(changed_since: str | None) -> RunScope:
    return "full" if changed_since is None else "narrowed"


def _take_outcome(checked: CheckedStep) -> StepOutcome:
    return checked.outcome


@dataclass(frozen=True)
class Claim:
    """What a verification runs with: its steps' ``context``, the ``reuse`` of earlier passes, the
    ``proofs`` the task carries, which run before its checks, the spec folder as configured,
    ``spec_folder``, the changes to it the task's appeals ``agreed``, each path's new text or
    ``None`` for a deletion, and the checks the work adds or edits, ``work_checks``, which run
    after the configured ones."""

    context: StepContext = NO_CONTEXT
    reuse: Reuse | ReuseStop | None = None
    proofs: tuple[StoredProof, ...] = ()
    spec_folder: str | None = None
    agreed: Mapping[str, str | None] = field(default_factory=dict)
    work_checks: WorkChecks = NO_ADDED_CHECKS


NO_CLAIM = Claim()


@dataclass(frozen=True)
class Verification:
    run_step: StepRunner
    write_tree: WriteTree | None = None
    fallback_fixes: int = MAX_FALLBACK_FIXES
    changed_paths: ChangedPaths | None = None
    read_bundle: ReadBundle | None = None
    open_tree_files: OpenTreeFiles | None = None


class Verifier:
    """A verification already going finishes with the checks it started with. Each verification and
    each step run on its own holds a slot at :attr:`seat` while it runs, waiting in line for one
    first."""

    def __init__(
        self,
        verification: Verification,
        checks: TaskChecks,
        tasks: Tasks,
        publish: Publish,
        tree: CoderTree | None = None,
    ) -> None:
        self.verification = verification
        self._checks = checks
        self._progress = _pending(checks())
        self._tasks = tasks
        self._board = tasks.board
        self._publish = publish
        self._tree = tree
        self.telemetry: Telemetry = _NO_TELEMETRY
        self.seat: CheckSeat = UNCAPPED
        self.images = StepImages()
        self.steps_changed: Callable[[], None] = ignore_change
        self.spec_steps = SpecSteps(None, None, publish, ignore_change)
        self.session_commands: SessionCommands = _list_no_session_commands
        self.fails_before: CheckFailsBefore = _skip_fails_before
        self.work_checks: ReadWorkChecks = read_no_work_checks

    @property
    def task_checks(self) -> tuple[VerificationStep, ...]:
        return self._checks()

    @property
    def step_names(self) -> tuple[str, ...]:
        return tuple(step.name for step in self._checks())

    async def list_steps(
        self, task_id: str, proofs: Sequence[StoredProof], added: Sequence[VerificationStep] = ()
    ) -> tuple[VerificationStep, ...]:
        """The steps task ``task_id`` carrying ``proofs`` verifies with: its spec steps, then the
        task checks, then the checks its work ``added`` or edited, its spec marker's commands
        known from the session's proofs too, as its copy's are. Raises :class:`TreeFailed` when
        git can't read the spec marker."""
        session = await list_copy_session_commands(self.session_commands, proofs)
        spec = await self.spec_steps.list_steps(task_id, proofs, session)
        return (*spec, *self._checks(), *added)

    async def read_work_checks(self, root: str) -> WorkChecks:
        """The checks the work at ``root`` adds or edits in its config. Raises
        :class:`TreeFailed` when git can't read it."""
        return await self.work_checks(root)

    @property
    def progress(self) -> StepProgress:
        return self._progress

    async def use_steps(self) -> None:
        self._progress = _pending(self._checks())
        await self.publish_steps()
        self.steps_changed()

    async def reset(self) -> None:
        self._progress = _pending(self._checks())
        await self.publish_steps()

    async def state_before(self, task: TaskSpec, root: str) -> Tree:
        if not may_change_files(task):
            return NotTaken()
        return await self.write_tree(root)

    async def check(
        self,
        task_id: str,
        before: Tree,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> StepFailure | Killed | MissingTool | None:
        """Verify task ``task_id`` at ``root``, returning the first failure, Orbit's refusal of a
        change to the spec folder or the ``[spec]`` setting first of all, then the claim's work
        config that doesn't load; the checks the work adds or edits run after the others. Raises
        :class:`TreeFailed` when git can't read the work's changes, the spec folder, its marker or
        the config, or when a fix in a project with a guarded spec folder knows neither tree to
        compare from."""
        state = self._board.get(task_id)
        after = await self.write_tree(root) if isinstance(before, str) else NotTaken()
        refusal = await self._refuse_claim(
            root, _SpecFix(state.fixes, fixing), TreePair(before, after), claim
        )
        if refusal is not None:
            record_result(refusal)
            return refusal
        picked = await self.choose_steps(task_id, root, (before, after), fixing, claim)
        proofs = build_proof_steps(claim.proofs)
        reason = skip_reason(
            state.task,
            before,
            after,
            verified_as=choose_verified_as(state.fixes, proofs),
            picked=picked.picked,
        )
        if reason is not None:
            self._progress = self._progress.skip()
            await self.publish_steps()
            await self._publish(VerificationSkipped(task_id=task_id, reason=reason))
            current_span().set_attributes({AttributeKey.VERIFY_RESULT: "skipped"})
            return None
        await self._tasks.change_task(
            task_id, lambda board: board.set_status(task_id, "verifying", self._tasks.now())
        )
        steps = (*proofs, *picked.steps)
        reuse = stop_for_proofs(claim.reuse, proofs, claim.agreed)
        outcome = await self._count_reused(reuse, steps, root, after)
        reused = 0 if outcome is None else await self._note_reuse(outcome)
        image = self.images.choose_image() if claim.context.image is None else claim.context.image
        variants = list_hidden_variants(claim.proofs)
        runner = self._runner(StepContext(claim.context.request, image), variants)
        fails_before = self._make_fails_before_check(
            task_id, _CheckedWork(root, after), claim.proofs, image
        )
        between = _CheckBetween(len(proofs), fails_before)
        with self.images.hold_image(image):
            async with self.seat.hold(choose_work_rank("verify"), task_id):
                verifying = self._verify(task_id, steps, root, runner, (reused, between))
                failure = await self._tidily(verifying)
        record_result(failure)
        return failure

    def _make_fails_before_check(
        self,
        task_id: str,
        work: _CheckedWork,
        proofs: Sequence[StoredProof],
        image: StepImage,
    ) -> Callable[[], Awaitable[StepFailure | None]]:
        async def check() -> StepFailure | None:
            if not isinstance(work.after, str):
                return None
            return await self.fails_before(task_id, work.root, work.after, proofs, image)

        return check

    async def _refuse_claim(
        self, root: str, fix: _SpecFix, trees: TreePair, claim: Claim
    ) -> StepFailure | None:
        spec = await self._refuse_spec_change(root, fix, trees, claim)
        return spec or refuse_unloadable(claim.work_checks)

    async def _refuse_spec_change(
        self,
        root: str,
        fix: _SpecFix,
        trees: TreePair,
        claim: Claim,
    ) -> StepFailure | None:
        comparable = find_comparable_trees(trees.before, trees.after)
        open_tree_files = self.verification.open_tree_files
        if comparable is None or open_tree_files is None:
            return None
        tree = open_tree_files(root)
        work_base = None if fix.fixes is None else await self._find_work_base()
        start, now = comparable
        chosen = choose_spec_trees(fix.fixes, fix.fixing, ComparedTrees(start, now), work_base)
        changes = await self._find_spec_changes(root, tree, chosen, claim)
        if changes is None:
            return None
        compared = ComparedWork(changes.since.before, changes.since.after)
        change = await read_spec_change(
            tree, claim.spec_folder, chosen.base, compared, changes.changed
        )
        reason = await self._find_claim_reason(change, claim)
        return None if reason is None else StepFailure(SPEC_FOLDER_STEP, reason)

    async def _find_claim_reason(self, change: SpecChange, claim: Claim) -> str | None:
        return await judge_spec_change(
            change, claim.spec_folder, claim.proofs, self._list_session_commands, claim.agreed
        )

    async def _list_session_commands(self) -> Sequence[OfferedCommand] | ProofsUnread:
        return await read_session_proofs(self.session_commands, word_claim_proofs_unread)

    async def _find_work_base(self) -> str | None:
        return None if self._tree is None else await self._tree.find_work_base()

    async def _find_spec_changes(
        self, root: str, tree: TreeFiles, chosen: SpecTreesChosen, claim: Claim
    ) -> _SpecChanges | None:
        match chosen:
            case SpecTrees(since=since):
                return _SpecChanges(since, await self._list_spec_changes(root, since))
            case SpecFixTrees(since=since, chain=chain):
                since_chain = await self._list_spec_changes(root, chain)
                since_base = await self._list_spec_changes(root, since)
                return _SpecChanges(since, find_chain_changes(frozenset(since_chain), since_base))
            case SpecUnstarted(base=base):
                if await _is_spec_guarded(tree, base, claim):
                    raise TreeFailed(SPEC_UNSTARTED)
                return None
            case _:
                assert_never(chosen)

    async def _list_spec_changes(self, root: str, trees: ComparedTrees) -> list[str]:
        changed_paths = self.verification.changed_paths
        listed = (
            NotTaken()
            if changed_paths is None
            else await changed_paths(root, trees.before, trees.after)
        )
        if isinstance(listed, GitFailed | NotTaken):
            raise TreeFailed(SPEC_UNLISTED)
        return listed

    async def choose_steps(
        self,
        task_id: str,
        root: str,
        trees: tuple[Tree, Tree],
        fixing: FixTarget | None,
        claim: Claim,
    ) -> PickedSteps:
        fixes = self._board.get(task_id).fixes
        steps = await self.list_steps(task_id, claim.proofs, list_added_steps(claim.work_checks))
        return await self._pick(fixes, steps, root, trees, fixing)

    async def run_pass(
        self,
        task_id: str,
        root: str,
        trees: tuple[Tree, Tree],
        fixing: FixTarget | None,
        claim: Claim,
    ) -> PassRun:
        """The steps verification would pick between ``trees`` now for a task carrying the
        ``claim``'s proofs, with what each run from its context up to the first that doesn't
        pass made of the tree, starting from the second of ``trees``; each step holds a check
        slot of its own."""
        picked = await self.choose_steps(task_id, root, trees, fixing, claim)
        start = trees[1]

        async def run(step: VerificationStep, done: tuple[CheckedStep, ...]) -> CheckedStep:
            before = done[-1].tree_after if done else start
            return await self.run_from(step, root, task_id, StepStart(before), claim.context)

        checked = await run_until_unpassed(picked.steps, run, _take_outcome)
        return PassRun(picked.steps, checked)

    async def is_called_for(
        self,
        step: VerificationStep,
        task_id: str,
        root: str,
        trees: tuple[Tree, Tree],
        fixing: FixTarget | None = None,
    ) -> bool:
        before, now = trees
        if before == now:
            return True
        fixes = self._board.get(task_id).fixes
        return bool((await self._pick(fixes, (step,), root, trees, fixing)).steps)

    def find_changed_since(
        self,
        step: VerificationStep,
        task_id: str,
        trees: tuple[Tree, Tree],
        fixing: FixTarget | None = None,
    ) -> str | None:
        fixes = self._board.get(task_id).fixes
        start, now = choose_compared_trees(fixes, fixing, trees)
        return choose_changed_since(step, start, now)

    async def _pick(
        self,
        fixes: str | None,
        steps: tuple[VerificationStep, ...],
        root: str,
        trees: tuple[Tree, Tree],
        fixing: FixTarget | None,
    ) -> PickedSteps:
        target = None if fixes is None else fixing
        changed = await self._list_changed(steps, root, choose_compared_trees(fixes, target, trees))
        return pick_steps(steps, changed, _find_fix_state(fixes, target))

    async def _count_reused(
        self,
        reuse: Reuse | ReuseStop | None,
        steps: tuple[VerificationStep, ...],
        root: str,
        after: Tree,
    ) -> ReuseOutcome | None:
        match reuse:
            case None:
                return None
            case ReuseStop():
                return stop_reuse(reuse, steps)
            case Reuse(window=window, environment=environment):
                tree_now = after if isinstance(after, str) else await self.write_tree(root)
                return count_reusable_steps(window, steps, tree_now, environment)
            case _:
                assert_never(reuse)

    async def _note_reuse(self, outcome: ReuseOutcome) -> int:
        record_reuse(outcome)
        await self._publish(Notice(message=word_reuse(outcome)))
        return outcome.reused

    async def _list_changed(
        self, configured: tuple[VerificationStep, ...], root: str, trees: tuple[Tree, Tree]
    ) -> PathsChanged:
        changed_paths = self.verification.changed_paths
        comparable = find_comparable_trees(*trees)
        if changed_paths is None or comparable is None or not is_picking_by_changes(configured):
            return NotTaken()
        return await changed_paths(root, *comparable)

    async def list_work(self, root: str, start: Tree) -> TaskWork:
        """The docs bundle in the working tree at ``root`` and the paths changed in it since the
        tree ``start``, or why git couldn't give them."""
        compared = compare_trees(start, await self.write_tree(root))
        if isinstance(compared, WorkUnlisted):
            return compared
        return await self._list_compared(root, *compared)

    async def _list_compared(self, root: str, start: str, now: str) -> TaskWork:
        read_bundle, changed_paths = self.verification.read_bundle, self.verification.changed_paths
        if read_bundle is None or changed_paths is None:
            return WorkUnlisted(NO_LISTING)
        try:
            texts = await read_bundle(root, now)
        except TreeFailed as exc:
            return WorkUnlisted(str(exc))
        changed = await changed_paths(root, start, now) if has_bundle(texts) else ()
        return await asyncio.to_thread(list_task_work, texts, changed)

    async def try_proofs(
        self, task_id: str, proofs: Sequence[StoredProof], root: str, image: StepImage
    ) -> tuple[tuple[VerificationStep, StepOutcome], ...]:
        """Each of ``proofs`` with how it came out at ``root`` from ``image``, run as
        verification runs it, up to the first that doesn't pass, holding one check slot and the
        image throughout; nothing is published of the runs."""
        steps = build_proof_steps(proofs)
        runner = self._runner(StepContext(image=image), list_hidden_variants(proofs))

        async def run(step: VerificationStep, done: tuple[StepOutcome, ...]) -> StepOutcome:
            return await runner(step, root)

        with self.images.hold_image(image):
            async with self.seat.hold(choose_work_rank("verify"), task_id):
                outcomes = await self._tidily(run_until_unpassed(steps, run, _keep_outcome))
        return tuple(zip(steps, outcomes, strict=False))

    async def run_one(
        self,
        step: VerificationStep,
        root: str,
        asker: str,
        context: StepContext = NO_CONTEXT,
        changed_since: str | None = None,
    ) -> StepOutcome:
        """How ``step`` came out at ``root``; ``changed_since``, when given, reaches the
        container of every run of it, a run again after the system killed it included."""
        async with self.seat.hold(choose_work_rank("verify"), asker):
            runner = self._runner(context, {}, changed_since)
            return await self._tidily(runner(step, root))

    async def run_from(
        self,
        step: VerificationStep,
        root: str,
        asker: str,
        start: StepStart,
        context: StepContext = NO_CONTEXT,
    ) -> CheckedStep:
        """How ``step`` came out run from ``start``, with the tree it left at ``root``; the run
        holds a check slot of its own, as :meth:`run_one` does."""
        outcome = await self.run_one(step, root, asker, context, start.changed_since)
        after = await self.write_tree(root)
        return CheckedStep(outcome, start.tree_before, after, _find_scope(start.changed_since))

    def _runner(
        self, context: StepContext, variants: VariantSteps, changed_since: str | None = None
    ) -> RunStep:
        chosen = self.images.choose_image() if context.image is None else context.image
        step_runner = self.verification.run_step
        shared = self.images.make_runner(
            step_runner, chosen, added=AddedVariables(changed_since=changed_since)
        )
        run_step = self.images.add_variants(shared, step_runner, chosen, variants)
        request = context.request
        traced = run_step if request is None else traced_steps(self.telemetry, request, run_step)
        return retry_kills(traced, self.seat.alone, self._publish)

    async def _tidily(self, checks: Awaitable[T]) -> T:
        if self._tree is None:
            return await checks
        before = await self._tree.untracked()
        result = await checks
        created = await self._tree.untracked() - before
        if created:
            await self._tree.ignore(created)
            files = ", ".join(sorted(created))
            message = (
                f"Orbit's checks created files git doesn't ignore ({files}); orbit now ignores"
                " them in .git/info/exclude. Consider adding them to .gitignore."
            )
            await self._publish(Notice(message=message))
        return result

    async def write_tree(self, root: str) -> Tree:
        write_tree = self.verification.write_tree
        if write_tree is None:
            return NotTaken()
        return await write_tree(root)

    async def skip_unchanged(self, task_id: str) -> None:
        self._progress = self._progress.skip()
        await self.publish_steps()
        await self._publish(VerificationSkipped(task_id=task_id, reason="unchanged"))

    async def cancel(self) -> None:
        self._progress = self._progress.cancel_running()
        await self.publish_steps()

    async def publish_steps(self) -> None:
        if self._progress.steps:
            await self._publish(VerificationChanged(steps=self._progress.steps))

    async def _verify(
        self,
        task_id: str,
        steps: tuple[VerificationStep, ...],
        root: str,
        run_step: RunStep,
        start: tuple[int, _CheckBetween],
    ) -> StepFailure | Killed | MissingTool | None:
        reused, between = start
        started = time.monotonic()
        progress = _pending(steps)

        async def on_step(number: int, status: StepReport) -> None:
            nonlocal started, progress
            progress = progress.set(number, show_status(status))
            self._progress = progress
            await self.publish_steps()
            if status == "running":
                started = time.monotonic()
                await self._publish(VerificationStarted(task_id=task_id, step=number))
                return
            _record_step(steps[number].name, status, _measure(status, started))
            await self._publish(_describe_finish(task_id, number, status))

        async def run_from(first: int, end: int) -> StepFailure | Killed | MissingTool | None:
            async def on_run(number: int, status: StepReport) -> None:
                await on_step(first + number, status)

            return await find_unpassed(steps[first:end], run_step, root, on_run)

        for number in range(reused):
            await on_step(number, "reused")
        split = max(reused, between.after)
        failure = await run_from(reused, split)
        if failure is None and between.after:
            failure = await between.check()
        return failure if failure is not None else await run_from(split, len(steps))


async def _is_spec_guarded(tree: TreeFiles, base: str, claim: Claim) -> bool:
    at = await read_spec_folder(tree, claim.spec_folder, base)
    return choose_guarded_folder(at.listed, claim.spec_folder, len(claim.proofs)) is not None


async def _list_no_session_commands() -> Sequence[OfferedCommand]:
    return ()


async def _skip_fails_before(
    task_id: str, root: str, after: str, proofs: Sequence[StoredProof], image: StepImage
) -> StepFailure | None:
    return None


@dataclass(frozen=True)
class _SpecFix:
    fixes: str | None
    fixing: FixTarget | None


@dataclass(frozen=True)
class _SpecChanges:
    since: ComparedTrees
    changed: list[str]


@dataclass(frozen=True)
class _CheckedWork:
    root: str
    after: Tree


@dataclass(frozen=True)
class _CheckBetween:
    """The ``check`` run once the first ``after`` steps pass, before the rest; none runs when
    ``after`` is 0."""

    after: int
    check: Callable[[], Awaitable[StepFailure | None]]


def _describe_finish(task_id: str, step: int, status: StepReport) -> VerificationFinished:
    return VerificationFinished(task_id=task_id, step=step, result=_choose_result(status))


def _choose_result(status: StepReport) -> VerificationResult:
    match status:
        case "passed" | "reused":
            return status
        case _:
            return "failed"


def _find_fix_state(fixes: str | None, fixing: FixTarget | None) -> FixState:
    if fixes is None:
        return NotAFix()
    if fixing is None or fixing.step is None:
        return FixOfUnknownStep()
    return FixOfStep(fixing.step)


def _pending(steps: Iterable[VerificationStep]) -> StepProgress:
    return StepProgress.of(step.name for step in steps)


def _measure(result: StepReport, started: float) -> float:
    return 0.0 if result == "reused" else (time.monotonic() - started) * 1000


def _record_step(name: str, result: StepReport, duration_ms: float) -> None:
    attributes: Attributes = {
        AttributeKey.STEP_NAME: name,
        AttributeKey.STEP_RESULT: result,
        AttributeKey.STEP_DURATION_MS: duration_ms,
    }
    current_span().event(SpanEventName.VERIFY_STEP, attributes)


def record_reuse(outcome: ReuseOutcome) -> None:
    stop = outcome.stop
    current_span().set_attributes(
        {
            AttributeKey.VERIFY_REUSE: outcome.reused if stop is None else stop.reason,
            AttributeKey.VERIFY_REUSE_DETAIL: _find_recorded_detail(stop),
            AttributeKey.VERIFY_REUSE_STRAYS: 0 if stop is None else stop.strays,
        }
    )


def _find_recorded_detail(stop: ReuseStop | None) -> str:
    if stop is None or stop.reason == "strays":
        return ""
    return stop.detail


def record_result(failure: StepFailure | Killed | MissingTool | None) -> None:
    found = convert_missing(failure)
    if found is None:
        current_span().set_attributes({AttributeKey.VERIFY_RESULT: "passed"})
        return
    step, result = (found.step, "killed") if isinstance(found, Killed) else (found.step, "failed")
    current_span().set_attributes(
        {AttributeKey.VERIFY_RESULT: result, AttributeKey.VERIFY_FAILED_STEP: step.name}
    )
