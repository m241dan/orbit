"""Verifying a task once its agent is done: which steps run, and reporting their progress."""

import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import TypeVar

from orbit.agent.application.agent_trace import traced_steps
from orbit.agent.application.check_slots import UNCAPPED, CheckSeat
from orbit.agent.application.ports import (
    ChangedPaths,
    CoderTree,
    Publish,
    StepRunner,
    Workspace,
)
from orbit.agent.application.task_trace import (
    VERIFY_FAILED_STEP,
    VERIFY_RESULT,
    VERIFY_STEP_EVENT,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.verification import (
    MAX_FALLBACK_FIXES,
    FixOfStep,
    FixOfUnknownStep,
    FixState,
    FixTarget,
    NotAFix,
    StepProgress,
    VerificationStep,
    find_comparable_trees,
    is_picking_by_changes,
    may_change_files,
    pick_steps,
    skip_reason,
)
from orbit.protocol import (
    Notice,
    StepStatus,
    TaskSpec,
    VerificationChanged,
    VerificationFinished,
    VerificationSkipped,
    VerificationStarted,
)
from orbit.tracing import Attributes, NoTelemetry, Span, Telemetry, current_span

T = TypeVar("T")

_NO_TELEMETRY = NoTelemetry()


def _unwatched() -> None:
    """Note a change no one watches."""


Failure = tuple[VerificationStep, str]
"""The step that failed and its output."""

OnStep = Callable[[int, StepStatus], Awaitable[None]]
"""Told a step's number and its new status: ``running``, then ``passed`` or ``failed``."""

TaskChecks = Callable[[], tuple[VerificationStep, ...]]
"""The task checks configured now, as their owner, the desk's agents, holds them."""


async def first_failure(
    steps: Iterable[VerificationStep],
    run_step: StepRunner,
    root: str,
    on_step: OnStep | None = None,
) -> Failure | None:
    """Run ``steps`` in order at ``root`` through ``run_step`` until one fails; returns that
    failure. ``on_step``, if given, hears of each step's progress."""
    for number, step in enumerate(steps):
        if on_step is not None:
            await on_step(number, "running")
        passed, output = await run_step(step, root)
        if on_step is not None:
            await on_step(number, "passed" if passed else "failed")
        if not passed:
            return step, output
    return None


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
    a seat is given."""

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
        # Called once the steps changed, as a reloaded config sets them, and are reported.
        self.steps_changed: Callable[[], None] = _unwatched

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
        request: Span | None = None,
        fixing: FixTarget | None = None,
    ) -> Failure | None:
        """Verify task ``task_id`` at ``root``, unless there's nothing to verify; returns the
        first failure.

        ``before`` is what :meth:`state_before` returned when the task started, ``request``
        the span of the agent's call it's verified for, if any, and ``fixing`` what the task
        fixes, if it's a fix whose target is known: a fix without one runs every step, and a
        task that's no fix ignores it.
        """
        state = self._board.get(task_id)
        configured = self._checks()
        after = None if before is None else await self.fingerprint(root)
        target = None if state.fixes is None else fixing
        trees = _choose_trees(state.fixes, target, (before, after))
        changed = await self._changed(configured, root, trees)
        picked = pick_steps(configured, changed, _find_fix_state(state.fixes, target))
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
            current_span().set_attributes({VERIFY_RESULT: "skipped"})
            return None
        await self._tasks.change_task(task_id, lambda board: board.set_status(task_id, "verifying"))
        runner = self._runner(request)
        async with self.seat.hold(task_id):
            failure = await self._tidily(self._verify(task_id, picked.steps, root, runner))
        record_result(failure)
        return failure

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
        self, step: VerificationStep, root: str, asker: str, request: Span | None = None
    ) -> tuple[bool, str]:
        """Run ``step`` at ``root`` on its own, as the agent working on task ``asker`` asked, in
        the call whose span is ``request``, if any, holding a check run's slot for that task;
        returns its result."""
        async with self.seat.hold(asker):
            return await self._tidily(self._runner(request)(step, root))

    def _runner(self, request: Span | None) -> StepRunner:
        """What runs a step: timing it as a child of ``request``, the span of the agent's call
        it runs for, if there is one."""
        run_step = self.verification.run_step
        return run_step if request is None else traced_steps(self.telemetry, request, run_step)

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
        self, task_id: str, steps: tuple[VerificationStep, ...], root: str, run_step: StepRunner
    ) -> Failure | None:
        """Run ``steps`` at ``root`` after task ``task_id`` through ``run_step``, reporting this
        run's progress over them; returns the first failure."""

        started = time.monotonic()
        progress = _pending(steps)

        async def on_step(number: int, status: StepStatus) -> None:
            nonlocal started, progress
            progress = progress.set(number, status)
            self._progress = progress
            await self.publish_steps()
            if status == "running":
                started = time.monotonic()
                await self._publish(VerificationStarted(task_id=task_id, step=number))
            else:
                _record_step(steps[number].name, status, started)
                passed = status == "passed"
                await self._publish(
                    VerificationFinished(task_id=task_id, step=number, passed=passed)
                )

        return await first_failure(steps, run_step, root, on_step)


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


def _record_step(name: str, result: StepStatus, started: float) -> None:
    """Record on the current span that the step ``name``, run since ``started``, ended as
    ``result``."""
    duration_ms = (time.monotonic() - started) * 1000
    attributes: Attributes = {"name": name, "result": result, "duration_ms": duration_ms}
    current_span().event(VERIFY_STEP_EVENT, attributes)


def record_result(failure: Failure | None) -> None:
    """Record on the current span whether verification passed, or the step that failed."""
    if failure is None:
        current_span().set_attributes({VERIFY_RESULT: "passed"})
        return
    step, _ = failure
    current_span().set_attributes({VERIFY_RESULT: "failed", VERIFY_FAILED_STEP: step.name})
