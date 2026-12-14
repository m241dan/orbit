"""A background check run, the workflow the startup check and the named sets' runs share: shown
as a ``checker`` agent from its start to its exit, its steps' progress shown as they run, its
setup and then its steps run holding one check run's slot, and its end, cancelled, broken by
git or finished, told as the agent's exit reason.

What a run checks and how it reports what it found are its owner's; so is its wording.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.ports import Publish, StepRunner, TreeFailed
from orbit.agent.application.verifier import Failure, first_failure, retry_kills
from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.verification import (
    Killed,
    StepProgress,
    StepReport,
    VerificationStep,
    show_status,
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
)
from orbit.tracing import current_span

ROLE = "checker"


@dataclass(frozen=True)
class CheckRunSite:
    """The means by which a run runs its steps: each through the runner ``runner`` builds, afresh
    for each run inside its span, running a step the system killed again, its setup through the
    one ``set_up`` builds, if given, else ``runner``'s; publishing with ``publish``; and holding
    a check run's slot at ``seat`` from its setup to its last step."""

    runner: Callable[[], StepRunner]
    publish: Publish
    seat: CheckSeat
    set_up: Callable[[], StepRunner] | None = None


@dataclass(frozen=True)
class CheckWording:
    """The words a run ends with: the ``cancelled`` notice, and the ``name`` its "couldn't run"
    message gives it."""

    cancelled: str
    name: str


class CheckRun:
    """A run of ``steps`` at ``site``, shown as the agent ``agent_id``, with ``show`` called
    each time :attr:`progress` changes, and once as the run starts."""

    def __init__(
        self,
        agent_id: str,
        steps: tuple[VerificationStep, ...],
        site: CheckRunSite,
        show: Callable[[], Awaitable[None]],
    ) -> None:
        self._agent_id = agent_id
        self._steps = steps
        self._site = site
        self._show = show
        self.progress = StepProgress.of(step.name for step in steps)
        self._announced = False  # Whether its start is published and its exit isn't.

    @property
    def agent(self) -> RunningAgent | None:
        """The run as a running agent, between publishing its start and its exit."""
        if not self._announced:
            return None
        return RunningAgent(agent_id=self._agent_id, role=ROLE, task_id=STARTUP_TASK)

    async def run[R](
        self,
        check: Callable[[], Awaitable[R]],
        report: Callable[[R], Awaitable[None]],
        wording: CheckWording,
    ) -> None:
        """Publish the run's start, show it, then ``check`` and ``report`` what it found, as
        worded by ``wording``, publishing the run's exit however it ends."""
        publish = self._site.publish
        await publish(AgentStarted(agent_id=self._agent_id, role=ROLE, task_id=STARTUP_TASK))
        self._announced = True
        await self._show()
        reason: AgentExitReason = "killed"
        try:
            reason = await self._check(check, report, wording)
        finally:
            self._announced = False
            await publish(AgentExited(agent_id=self._agent_id, reason=reason))

    async def _check[R](
        self,
        check: Callable[[], Awaitable[R]],
        report: Callable[[R], Awaitable[None]],
        wording: CheckWording,
    ) -> AgentExitReason:
        """Run ``check`` and ``report`` what it found; returns how the run's agent exits."""
        publish = self._site.publish
        try:
            found = await check()
        except asyncio.CancelledError:
            await self._cancel_running()
            await publish(Notice(message=wording.cancelled))
            raise
        except TreeFailed as exc:  # Git couldn't make the snapshot.
            message = f"{wording.name} couldn't run: {exc}"
            current_span().error(message, exc)
            await publish(ErrorOccurred(code=GIT_FAILED, message=message))
            return "crashed"
        await report(found)
        return "finished"

    async def verify(self, root: str, setup: Setup | None) -> Failure | Killed | None:
        """Set ``root`` up with ``setup``, if given, then run the steps there, holding a check
        run's slot throughout; returns the first failure, or the step the system killed."""
        site = self._site
        runner = self._add_retries(site.runner())
        async with site.seat.hold():
            if setup is not None:
                set_up = runner if site.set_up is None else self._add_retries(site.set_up())
                failure = await first_failure((setup_step(setup),), set_up, root)
                if failure is not None:
                    return failure
            return await first_failure(self._steps, runner, root, self._set_step)

    def _add_retries(self, run_step: StepRunner) -> StepRunner:
        """The runner ``run_step`` becomes, running a step the system killed again, as
        :func:`retry_kills` says."""
        return retry_kills(run_step, self._site.seat.alone, self._site.publish)

    async def _cancel_running(self) -> None:
        """Mark the step running, if any, cancelled."""
        cancelled = self.progress.cancel_running()
        if cancelled != self.progress:
            self.progress = cancelled
            await self._show()

    async def _set_step(self, number: int, status: StepReport) -> None:
        self.progress = self.progress.set(number, show_status(status))
        await self._show()
