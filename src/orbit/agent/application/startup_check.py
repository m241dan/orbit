"""The startup check: the task checks, run once on the base commit as orbit starts, so a
broken setup shows up while the user types their first prompt rather than on the first task.

It runs in the background, in a read-only snapshot of the base commit like a review, so it never
races with an agent in the coder's tree. It shows in the verification panel until a task's own
verification takes the panel over, and in the agents pane as an agent that can be cancelled. Each
run is traced in an ``orbit.startup_check`` span, as :class:`StartupTracing` says. A trigger with
``checks = "task-checks"`` starts it, on ``session_started``, and the step that fails raises
``startup_check_failed``, whose triggers may add a task to fix it; a step the system killed
every time fails the check too, but raises nothing, as the machine failed rather than the code.
When a landing changes the task
checks, it's renewed over the new ones and runs again, against the new base.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from orbit.agent.application.check_slots import UNCAPPED, CheckSeat
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import CoderTree, Publish, StepRunner, TreeFailed
from orbit.agent.application.snapshots import snapshot_of
from orbit.agent.application.startup_trace import StartupTracing, fix_added
from orbit.agent.application.verifier import (
    Failure,
    Verification,
    convert_to_failure,
    first_failure,
    record_result,
    retry_kills,
)
from orbit.agent.domain.checks import setup_step
from orbit.agent.domain.verification import (
    Killed,
    StepProgress,
    StepReport,
    VerificationStep,
    can_raise_triggers,
    show_status,
    trim_output,
)
from orbit.protocol import (
    GIT_FAILED,
    STARTUP_TASK,
    AgentExited,
    AgentExitReason,
    AgentStarted,
    ErrorOccurred,
    Notice,
    RunningAgent,
    StartupChecked,
    VerificationChanged,
)
from orbit.tracing import current_span

AGENT_ID = "startup-check"
ROLE = "checker"
TITLE = "Startup check"
BASE = "HEAD"  # The main checkout's commit: the base, as orbit starts.
CANCELLED_NOTE = "Startup check cancelled."

AddFix = Callable[[VerificationStep, str], Awaitable[bool]]
"""Raises ``startup_check_failed`` for the step that failed, given its output, whose triggers
may add tasks to fix it; returns whether they added any."""


@dataclass(frozen=True)
class CheckSite:
    """Where the check runs: in a snapshot of ``tree``'s base, or without a tree in place, in
    ``root``, the workspace's directory, holding a check run's slot at ``seat`` from its setup
    to its last step."""

    tree: CoderTree | None
    root: str
    seat: CheckSeat = UNCAPPED


class StartupCheck:
    """Runs the task checks ``steps`` once at ``site``, through ``verification``'s step runner,
    in a snapshot set up with its tree's setup when it has a tree, publishing progress and the
    result. A failure goes to ``add_fix``, unless the system killed its step. Each run, its
    steps and its result are traced with :attr:`tracing`."""

    def __init__(
        self,
        verification: Verification,
        steps: tuple[VerificationStep, ...],
        site: CheckSite,
        publish: Publish,
        add_fix: AddFix,
    ) -> None:
        self._verification = verification
        self._steps = steps
        self._tree = site.tree
        self._root = site.root
        self._seat = site.seat
        self._publish = publish
        self._add_fix = add_fix
        self._progress = StepProgress.of(step.name for step in steps)
        self._shown = True  # Whether it still has the verification panel.
        self._started = False
        self._announced = False  # Whether its start is published and its exit isn't.
        self._background = Background("startup check", publish)
        self.tracing = StartupTracing()

    def start(self) -> None:
        self._started = True
        self._background.start(self._run())

    @property
    def started(self) -> bool:
        """Whether it was started, running or not."""
        return self._started

    @property
    def steps(self) -> tuple[VerificationStep, ...]:
        """The steps it runs."""
        return self._steps

    async def renew(self, steps: tuple[VerificationStep, ...]) -> None:
        """Stop the check, if it runs, and wait for it to, then have it run ``steps`` afresh:
        not started, each step pending, and shown in the verification panel once it starts."""
        await self._background.stop()
        self._steps = steps
        self._progress = StepProgress.of(step.name for step in steps)
        self._shown = True
        self._started = False

    def release_panel(self) -> None:
        """A task's verification takes the panel over from now on."""
        self._shown = False

    @property
    def running(self) -> bool:
        return self._background.running

    def on_stopped(self, stopped: Callable[[], None]) -> None:
        """Have ``stopped`` called once the check stops running."""
        self._background.ended = stopped

    @property
    def agent(self) -> RunningAgent | None:
        """The check as a running agent, between publishing its start and its exit."""
        if not self._announced:
            return None
        return RunningAgent(agent_id=AGENT_ID, role=ROLE, task_id=STARTUP_TASK)

    @property
    def panel(self) -> VerificationChanged | None:
        """What it shows in the verification panel; none before it starts, or once a task's
        verification took the panel over."""
        if not self._started or not self._shown:
            return None
        return self._panel()

    def cancel(self) -> None:
        self._background.cancel()

    async def stop(self) -> None:
        """Stop the check, if it runs, and wait for it to."""
        await self._background.stop()

    async def close(self) -> None:
        """Stop the check, if it runs, for good: it doesn't start from now on."""
        await self._background.close()

    async def _run(self) -> None:
        with self.tracing.run():
            await self._publish(AgentStarted(agent_id=AGENT_ID, role=ROLE, task_id=STARTUP_TASK))
            self._announced = True
            await self._show()
            reason: AgentExitReason = "killed"
            try:
                reason = await self._check()
            finally:
                self._announced = False
                await self._publish(AgentExited(agent_id=AGENT_ID, reason=reason))

    async def _check(self) -> AgentExitReason:
        try:
            found = await self._in_snapshot()
        except asyncio.CancelledError:
            await self._cancel_running()
            await self._publish(Notice(message=CANCELLED_NOTE))
            raise
        except TreeFailed as exc:  # Git couldn't make the snapshot.
            message = f"The startup check couldn't run: {exc}"
            current_span().error(message, exc)
            await self._publish(ErrorOccurred(code=GIT_FAILED, message=message))
            return "crashed"
        await self._report(found)
        return "finished"

    async def _in_snapshot(self) -> Failure | Killed | None:
        if self._tree is None:
            return await self._verify(self._root)
        async with snapshot_of(self._tree, BASE, self._publish) as root:
            return await self._verify(root)

    async def _verify(self, root: str) -> Failure | Killed | None:
        """Set up ``root``, then run the steps there, holding a check run's slot throughout;
        returns the first failure, or the step the system killed."""
        async with self._seat.hold():
            failure = await self._set_up(root)
            if failure is not None:
                return failure
            return await first_failure(self._steps, self._runner(), root, self._set)

    async def _set_up(self, root: str) -> Failure | Killed | None:
        """Run the tree's setup at ``root``, if it has one; returns its failure, or that the
        system killed it."""
        setup = self._tree.setup if self._tree else None
        if setup is None:
            return None
        return await first_failure((setup_step(setup),), self._runner(), root)

    def _runner(self) -> StepRunner:
        """What runs a step: timing it as a child of the run's span, and running it again if
        the system killed it."""
        traced = self.tracing.steps(self._verification.run_step)
        return retry_kills(traced, self._seat.alone, self._publish)

    async def _report(self, found: Failure | Killed | None) -> None:
        """Publish how the check came out, as ``found`` says, having the step that failed first
        fixed, as ``add_fix`` does, unless the system killed it, and then record it on the run's
        span."""
        if found is None:
            await self._publish(StartupChecked(passed=True))
            record_result(None)
            return
        step, output = convert_to_failure(found)
        added = await self._add_fix(step, output) if can_raise_triggers(found) else False
        await self._publish(
            StartupChecked(passed=False, step=step.name, output=trim_output(output))
        )
        # Only once it's reported, so a check cancelled or broken meanwhile names no failed step.
        record_result(found)
        if added:
            fix_added()

    async def _cancel_running(self) -> None:
        """Mark the step running, if any, cancelled."""
        cancelled = self._progress.cancel_running()
        if cancelled != self._progress:
            self._progress = cancelled
            await self._show()

    async def _set(self, number: int, status: StepReport) -> None:
        self._progress = self._progress.set(number, show_status(status))
        await self._show()

    async def _show(self) -> None:
        if self._shown:
            await self._publish(self._panel())

    def _panel(self) -> VerificationChanged:
        return VerificationChanged(steps=self._progress.steps, title=TITLE)
