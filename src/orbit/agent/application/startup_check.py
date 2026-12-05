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

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from orbit.agent.application.check_run import ROLE as ROLE
from orbit.agent.application.check_run import CheckRun, CheckRunSite, CheckWording
from orbit.agent.application.check_slots import UNCAPPED, CheckSeat
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import CoderTree, Publish, StepRunner
from orbit.agent.application.snapshots import snapshot_of
from orbit.agent.application.startup_trace import StartupTracing, fix_added
from orbit.agent.application.verifier import (
    Failure,
    Verification,
    convert_to_failure,
    record_result,
)
from orbit.agent.domain.verification import (
    Killed,
    VerificationStep,
    can_raise_triggers,
    trim_output,
)
from orbit.protocol import RunningAgent, StartupChecked, VerificationChanged

AGENT_ID = "startup-check"
TITLE = "Startup check"
BASE = "HEAD"  # The main checkout's commit: the base, as orbit starts.
CANCELLED_NOTE = "Startup check cancelled."
_WORDING = CheckWording(CANCELLED_NOTE, "The startup check")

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
        self._shown = True  # Whether it still has the verification panel.
        self._started = False
        self._check_run = self._new_run(steps)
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
        self._check_run = self._new_run(steps)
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
        return self._check_run.agent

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
            await self._check_run.run(self._in_snapshot, self._report, _WORDING)

    async def _in_snapshot(self) -> Failure | Killed | None:
        """Run the steps in a snapshot of the tree's base set up with its setup, or in the
        root without a tree; returns the first failure, or the step the system killed."""
        if self._tree is None:
            return await self._check_run.verify(self._root, None)
        async with snapshot_of(self._tree, BASE, self._publish) as root:
            return await self._check_run.verify(root, self._tree.setup)

    def _runner(self) -> StepRunner:
        """What runs a step: timing it as a child of the run's span, the current one."""
        return self.tracing.steps(self._verification.run_step)

    def _new_run(self, steps: tuple[VerificationStep, ...]) -> CheckRun:
        """A run of ``steps``."""
        site = CheckRunSite(self._runner, self._publish, self._seat)
        return CheckRun(AGENT_ID, steps, site, self._show)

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

    async def _show(self) -> None:
        if self._shown:
            await self._publish(self._panel())

    def _panel(self) -> VerificationChanged:
        return VerificationChanged(steps=self._check_run.progress.steps, title=TITLE)
