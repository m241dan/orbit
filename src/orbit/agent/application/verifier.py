"""Verifying a task once its agent is done: which steps run, and reporting their progress."""

import time
from collections.abc import Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import TypeVar, overload

from orbit.agent.application.agent_trace import traced_steps
from orbit.agent.application.check_slots import UNCAPPED, CheckSeat
from orbit.agent.application.container_steps import StepImages
from orbit.agent.application.ports import (
    ChangedPaths,
    CoderTree,
    Publish,
    RunStep,
    StepRunner,
    Workspace,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.check_reuse import Reuse, count_reusable_steps
from orbit.agent.domain.habitat_waits import MissingTool, find_missing_program
from orbit.agent.domain.step_images import StepImage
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
    StepKilled,
    StepOutcome,
    StepPassed,
    StepProgress,
    StepReport,
    VerificationStep,
    describe_retry,
    find_comparable_trees,
    is_picking_by_changes,
    may_change_files,
    pick_steps,
    show_status,
    skip_reason,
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


Failure = tuple[VerificationStep, str]
"""The step that failed and its output."""

OnStep = Callable[[int, StepReport], Awaitable[None]]
"""Told a step's number and its new status: ``running``, then ``passed``, ``failed`` or
``killed``; or, for a step that didn't run, ``reused``."""

Alone = Callable[[], AbstractAsyncContextManager[None]]
"""Runs a block of a check run holding a slot once no other check run holds one."""

TaskChecks = Callable[[], tuple[VerificationStep, ...]]
"""The task checks configured now, as their owner, the desk's agents, holds them."""


async def first_failure(
    steps: Iterable[VerificationStep],
    run_step: RunStep,
    root: str,
    on_step: OnStep | None = None,
) -> Failure | Killed | None:
    """Run ``steps`` in order at ``root`` through ``run_step`` until one fails or is killed;
    returns that failure, or that it was killed. ``on_step``, if given, hears of each step's
    progress."""
    return convert_missing(await find_unpassed(steps, run_step, root, on_step))


async def find_unpassed(
    steps: Iterable[VerificationStep],
    run_step: RunStep,
    root: str,
    on_step: OnStep | None = None,
) -> Failure | Killed | MissingTool | None:
    """Run ``steps`` as :func:`first_failure` does; returns the first that didn't pass: failed,
    failed for want of a program, or killed."""
    for number, step in enumerate(steps):
        if on_step is not None:
            await on_step(number, "running")
        outcome = await run_step(step, root)
        if on_step is not None:
            await on_step(number, _report(outcome))
        if not isinstance(outcome, StepPassed):
            return _classify_unpassed(step, outcome)
    return None


def _report(outcome: StepOutcome) -> StepReport:
    """How a step that came out as ``outcome`` stands."""
    if isinstance(outcome, StepPassed):
        return "passed"
    return "killed" if isinstance(outcome, StepKilled) else "failed"


def _classify_unpassed(
    step: VerificationStep, outcome: StepFailed | StepKilled
) -> Failure | Killed | MissingTool:
    """``step``'s failure with its output, the program it lacked, or that it was killed, as
    ``outcome`` says."""
    if isinstance(outcome, StepKilled):
        return Killed(step)
    program = find_missing_program(outcome, step.command)
    return (step, outcome.output) if program is None else MissingTool(step, program, outcome.output)


@overload
def convert_missing(found: Failure | MissingTool) -> Failure: ...


@overload
def convert_missing(found: Failure | Killed | MissingTool | None) -> Failure | Killed | None: ...


def convert_missing(found: Failure | Killed | MissingTool | None) -> Failure | Killed | None:
    """``found``, a step that lacked a program failing as any other step does, with its
    output."""
    if isinstance(found, MissingTool):
        return found.step, found.output
    return found


@overload
def convert_to_failure(found: Failure | Killed) -> Failure: ...


@overload
def convert_to_failure(found: Failure | Killed | None) -> Failure | None: ...


def convert_to_failure(found: Failure | Killed | None) -> Failure | None:
    """``found`` as a failure: a step killed fails with the line saying so."""
    if isinstance(found, Killed):
        return found.step, found.reason
    return found


def retry_kills(run_step: RunStep, alone: Alone, publish: Publish) -> RunStep:
    """``run_step``, running a step the system killed again, up to :data:`KILL_RETRIES` times,
    each once no other check run holds a slot, as ``alone`` waits, noting each retry with
    ``publish``; a step killed every time comes out killed."""

    async def rerun(
        step: VerificationStep, root: str, outcome: StepOutcome, retry: int
    ) -> StepOutcome:
        if not isinstance(outcome, StepKilled) or retry > KILL_RETRIES:
            return outcome
        await publish(Notice(message=describe_retry(step, retry)))
        async with alone():
            again = await run_step(step, root)
        return await rerun(step, root, again, retry + 1)

    async def run(step: VerificationStep, root: str) -> StepOutcome:
        return await rerun(step, root, await run_step(step, root), 1)

    return run


@dataclass(frozen=True)
class Claim:
    """The agent's claim that its task is done, which a verification answers: the span of its
    call, ``request``, what the verification may count passes from, ``reuse``, and the
    ``image`` its run's steps run as, the one it started with; each ``None`` when there's none,
    as for a verification no agent asked for, whose steps run as the habitat stands now."""

    request: Span | None = None
    reuse: Reuse | None = None
    image: StepImage | None = None


NO_CLAIM = Claim()
"""A verification no agent's claim asked for, which reuses nothing."""


@dataclass(frozen=True)
class Verification:
    """How tasks are checked once their turn completes.

    The task checks, which the desk's agents own, run in order through ``run_step`` until one
    fails. ``workspace`` tells whether a task changed any files; without it, every task counts as
    changing them. ``changed_paths`` tells which, from two of ``workspace``'s fingerprints, so a
    step with ``paths`` runs only for a task that changed one they match; without it, every step
    runs. A task's chain of fixes may queue ``fallback_fixes`` fix tasks for each step; the named
    sets run through ``run_step`` too, as triggers ask, rather than verifying tasks.
    """

    run_step: StepRunner
    workspace: Workspace | None = None
    fallback_fixes: int = MAX_FALLBACK_FIXES
    changed_paths: ChangedPaths | None = None


class Verifier:
    """Runs the task ``checks``, as their owner tells them when a verification starts, on
    ``tasks`` as ``verification`` says, in the coder's ``tree`` if any, publishing their progress
    as it goes; a verification already going finishes with the checks it started with. Of the
    checks, a task runs those its changes call for; a fix task, those the changes since the
    start of its chain of fixes call for, and the step it fixes besides, as its caller tells
    them. A task's
    verification is recorded on the current span, its result and each step's, and each step run
    for an agent's call is timed as a child of the call's span, with :attr:`telemetry`.
    :attr:`steps_changed` is told whenever the checks change. Each verification and each step
    run on its own holds a slot at :attr:`seat` while it runs, waiting in line for one first
    for the task it's for, the task verified or the asking agent's; the slots have no cap unless
    a seat is given. Its steps run where :attr:`images` says: nowhere, each refused, unless
    they're given."""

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

    @property
    def task_checks(self) -> tuple[VerificationStep, ...]:
        """The task checks that verify tasks now, as their owner tells them."""
        return self._checks()

    @property
    def step_names(self) -> tuple[str, ...]:
        """The names of the task checks that verify tasks now."""
        return tuple(step.name for step in self._checks())

    @property
    def progress(self) -> StepProgress:
        return self._progress

    async def use_steps(self) -> None:
        """The task checks changed: report those configured now, none of them run yet, and tell
        :attr:`steps_changed`. A verification already going finishes with the checks it
        started with."""
        self._progress = _pending(self._checks())
        await self.publish_steps()
        self.steps_changed()

    async def reset(self) -> None:
        """A task starts: report every task check configured now pending."""
        self._progress = _pending(self._checks())
        await self.publish_steps()

    async def state_before(self, task: TaskSpec, root: str) -> object:
        """The tree's state at ``root``, when it will tell whether ``task`` changed files."""
        if not may_change_files(task):
            return None
        return await self.fingerprint(root)

    async def check(
        self,
        task_id: str,
        before: object,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> Failure | Killed | MissingTool | None:
        """Verify task ``task_id`` at ``root``, unless there's nothing to verify; returns the
        first failure, told as the program its step lacked if it lacked one.

        ``before`` is what :meth:`state_before` returned when the task started, ``claim`` the
        agent's claim it's verified for, if any, and ``fixing`` what the task fixes, if it's a
        fix whose target is known: a fix without one runs every step, and a task that's no fix
        ignores it. With the claim's ``reuse``, the leading steps whose passes the agent's check
        window holds, as :func:`count_reusable_steps` counts them, are reused rather than run.
        A step the system killed runs again, as :func:`retry_kills` says; killed every time,
        it's returned as killed. The steps run from the claim's image, else from one chosen
        once as the habitat stands, held for the whole check so no removal of superseded images
        takes it between two steps.
        """
        state = self._board.get(task_id)
        configured = self._checks()
        after = None if before is None else await self.fingerprint(root)
        picked = await self._pick(state.fixes, configured, root, (before, after), fixing)
        reason = skip_reason(
            state.task,
            before,
            after,
            verified_as="task" if state.fixes is None else "fix",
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
        reused = await self._count_reused(claim.reuse, picked.steps, root, after)
        image = self.images.choose_image() if claim.image is None else claim.image
        runner = self._runner(claim.request, image)
        with self.images.hold_image(image):
            async with self.seat.hold(task_id):
                verifying = self._verify(task_id, picked.steps, root, runner, reused)
                failure = await self._tidily(verifying)
        record_result(failure)
        return failure

    async def is_called_for(
        self,
        step: VerificationStep,
        task_id: str,
        root: str,
        trees: tuple[object, object],
        fixing: FixTarget | None = None,
    ) -> bool:
        """Whether an agent on task ``task_id`` needs the ``step`` it asks for: when verification
        would run it for a task whose trees at ``root`` were ``trees`` before and now, fixing
        ``fixing``, and always while they're the same, as nothing is changed yet."""
        before, now = trees
        if before == now:
            return True
        fixes = self._board.get(task_id).fixes
        return bool((await self._pick(fixes, (step,), root, trees, fixing)).steps)

    async def _pick(
        self,
        fixes: str | None,
        steps: tuple[VerificationStep, ...],
        root: str,
        trees: tuple[object, object],
        fixing: FixTarget | None,
    ) -> PickedSteps:
        """Those of ``steps`` that verify a task whose trees at ``root`` were ``trees`` before and
        after, and that fixes task ``fixes``, if any, its target ``fixing`` if known."""
        target = None if fixes is None else fixing
        changed = await self._changed(steps, root, _choose_trees(fixes, target, trees))
        return pick_steps(steps, changed, _find_fix_state(fixes, target))

    async def _count_reused(
        self,
        reuse: Reuse | None,
        steps: tuple[VerificationStep, ...],
        root: str,
        after: object,
    ) -> int:
        """How many leading ``steps`` may be reused, as ``reuse`` says, on the tree at ``root``,
        fingerprinted as ``after`` when it was; none without ``reuse``."""
        if reuse is None:
            return 0
        tree_now = after if after is not None else await self.fingerprint(root)
        return count_reusable_steps(reuse.window, steps, tree_now, reuse.environment)

    async def _changed(
        self, configured: tuple[VerificationStep, ...], root: str, trees: tuple[object, object]
    ) -> list[str] | None:
        """The paths changed at ``root`` between the trees ``trees``; ``None`` when that can't
        be told, or needn't be, as the ``configured`` checks don't need it."""
        changed_paths = self.verification.changed_paths
        comparable = find_comparable_trees(*trees)
        if changed_paths is None or comparable is None or not is_picking_by_changes(configured):
            return None
        return await changed_paths(root, *comparable)

    async def run_one(
        self,
        step: VerificationStep,
        root: str,
        asker: str,
        request: Span | None = None,
        image: StepImage | None = None,
    ) -> StepOutcome:
        """Run ``step`` at ``root`` on its own, as the agent working on task ``asker`` asked, in
        the call whose span is ``request``, if any, as ``image``, its run's, says, holding a
        check run's slot for that task; returns how it came out, run again if the system killed
        it, as :func:`retry_kills` says."""
        async with self.seat.hold(asker):
            return await self._tidily(self._runner(request, image)(step, root))

    def _runner(self, request: Span | None, image: StepImage | None) -> RunStep:
        """What runs a step: as ``image`` says, else as the habitat stands now, timing it as a
        child of ``request``, the span of the agent's call it runs for, if there is one, and
        running it again if the system killed it."""
        chosen = self.images.choose_image() if image is None else image
        run_step = self.images.make_runner(self.verification.run_step, chosen)
        traced = run_step if request is None else traced_steps(self.telemetry, request, run_step)
        return retry_kills(traced, self.seat.alone, self._publish)

    async def _tidily(self, checks: Awaitable[T]) -> T:
        """Run ``checks`` in the coder's tree, then have git ignore files they created."""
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

    async def fingerprint(self, root: str) -> object:
        """The state of the tree at ``root`` now; ``None`` when it can't be told."""
        workspace = self.verification.workspace
        return None if workspace is None else await workspace(root)

    async def skip_unchanged(self, task_id: str) -> None:
        """Report that task ``task_id`` isn't verified again: nothing changed since it failed."""
        self._progress = self._progress.skip()
        await self.publish_steps()
        await self._publish(VerificationSkipped(task_id=task_id, reason="unchanged"))

    async def cancel(self) -> None:
        """The task was cancelled while verifying: mark the step in progress cancelled."""
        self._progress = self._progress.cancel_running()
        await self.publish_steps()

    async def publish_steps(self) -> None:
        """Report the steps' progress; there's none to report without steps."""
        if self._progress.steps:
            await self._publish(VerificationChanged(steps=self._progress.steps))

    async def _verify(
        self,
        task_id: str,
        steps: tuple[VerificationStep, ...],
        root: str,
        run_step: RunStep,
        reused: int,
    ) -> Failure | Killed | MissingTool | None:
        """Run ``steps`` at ``root`` after task ``task_id`` through ``run_step``, but for the
        first ``reused``, which pass without running, reporting this run's progress over them;
        returns the first failure, the program its step lacked, or the step killed."""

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

        async def on_run(number: int, status: StepReport) -> None:
            await on_step(reused + number, status)

        for number in range(reused):
            await on_step(number, "reused")
        return await find_unpassed(steps[reused:], run_step, root, on_run)


def _describe_finish(task_id: str, step: int, status: StepReport) -> VerificationFinished:
    """Step ``step`` of task ``task_id`` finished as ``status`` reports."""
    return VerificationFinished(task_id=task_id, step=step, result=_choose_result(status))


def _choose_result(status: StepReport) -> VerificationResult:
    """The result of a step that finished as ``status`` reports: passed or reused as it says, and
    failed otherwise."""
    match status:
        case "passed" | "reused":
            return status
        case _:
            return "failed"


def _choose_trees(
    fixes: str | None, fixing: FixTarget | None, trees: tuple[object, object]
) -> tuple[object, object]:
    """The trees whose difference picks the steps of a task whose own trees were ``trees``
    before and after: those, or for a fix of task ``fixes``, the start of its chain of fixes,
    ``fixing``'s, and its own end, so the work it lands is checked whole. A fix whose start
    isn't known has none, so every step runs."""
    if fixes is None:
        return trees
    _, after = trees
    return (None if fixing is None else fixing.start), after


def _find_fix_state(fixes: str | None, fixing: FixTarget | None) -> FixState:
    """Whether a task that fixes task ``fixes``, if any, is a fix, and of which step, as its
    target ``fixing`` says."""
    if fixes is None:
        return NotAFix()
    return FixOfUnknownStep() if fixing is None else FixOfStep(fixing.step)


def _pending(steps: Iterable[VerificationStep]) -> StepProgress:
    """Progress over ``steps``, none of them run yet."""
    return StepProgress.of(step.name for step in steps)


def _measure(result: StepReport, started: float) -> float:
    """How long, in milliseconds, a step that ended as ``result`` ran since ``started``: none,
    when it was reused rather than run."""
    return 0.0 if result == "reused" else (time.monotonic() - started) * 1000


def _record_step(name: str, result: StepReport, duration_ms: float) -> None:
    """Record on the current span that the step ``name``, run for ``duration_ms``
    milliseconds, ended as ``result``."""
    attributes: Attributes = {"name": name, "result": result, "duration_ms": duration_ms}
    current_span().event(SpanEventName.VERIFY_STEP, attributes)


def record_result(failure: Failure | Killed | MissingTool | None) -> None:
    """Record on the current span whether verification passed, or the step that failed or was
    killed."""
    found = convert_missing(failure)
    if found is None:
        current_span().set_attributes({AttributeKey.VERIFY_RESULT: "passed"})
        return
    step, result = (found.step, "killed") if isinstance(found, Killed) else (found[0], "failed")
    current_span().set_attributes(
        {AttributeKey.VERIFY_RESULT: result, AttributeKey.VERIFY_FAILED_STEP: step.name}
    )
