import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from typing import assert_never

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.closing import close_all
from orbit.agent.application.container_steps import (
    CheckoutSteps,
    RunEnv,
    SetUpCheckout,
    SetupUnpassed,
    SetUpWork,
    StepImages,
)
from orbit.agent.application.keeper import Clock, local_now
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import (
    CoderTree,
    HiddenFilesUnread,
    Publish,
    ReadHiddenFiles,
    ReadHiddenVariables,
    RunStep,
    SpecCopyFailed,
    StepRunner,
    TreeFailed,
    read_no_hidden_variables,
)
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.verifier import (
    convert_to_failure,
    convert_unpassed,
    list_failures,
    record_result,
    retry_kills,
    run_every_step,
    run_to_first_unpassed,
)
from orbit.agent.domain.checker_agents import CHECKER_ROLE, name_kept_directory
from orbit.agent.domain.containers import MountMode
from orbit.agent.domain.memory import choose_set_rank
from orbit.agent.domain.proofs import judge_steps
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import (
    CheckSet,
    Killed,
    StepFailed,
    StepFailure,
    StepOutcome,
    StepProgress,
    StepReport,
    Verdicts,
    VerificationStep,
    can_raise_triggers,
    choose_found,
    choose_visibility,
    list_unprepared,
    show_status,
    trim_output,
    withhold_output,
    word_hidden_files_unprepared,
    word_run_failure,
    word_set_cancelled,
    word_set_unrunnable,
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
    VerificationChanged,
)
from orbit.tracing import current_span

AGENT_PREFIX = "set-"


def set_agent(name: str) -> str:
    return f"{AGENT_PREFIX}{name}"


Found = StepFailure | Killed


@dataclass(frozen=True)
class StepsRan:
    failures: tuple[Found, ...] = ()
    verdicts: Verdicts = ()
    unprepared: frozenset[str] = frozenset()


def _judge_steps(steps: Sequence[VerificationStep], outcomes: Sequence[StepOutcome]) -> StepsRan:
    return StepsRan(
        list_failures(steps, outcomes),
        judge_steps(steps, outcomes),
        list_unprepared(steps, outcomes),
    )


@dataclass(frozen=True)
class SetResult:
    """``check_set`` is the set as the run ran it, hidden if it was hidden then or is now;
    ``failures`` is every step that failed or was killed, in order, ``found`` the first that
    failed, else the first killed; ``verdicts`` says how each step that ran came out, by its
    name, in order, and ``unprepared`` names those unstarted because orbit couldn't prepare
    them."""

    check_set: CheckSet
    commit: str
    trigger: str
    failures: tuple[Found, ...] = ()
    verdicts: Verdicts = ()
    unprepared: frozenset[str] = frozenset()

    @property
    def found(self) -> Found | None:
        return choose_found(self.failures)

    @property
    def failure(self) -> StepFailure | None:
        """A step the system killed fails with the line saying so."""
        return convert_to_failure(self.found)


def _start_progress(check_set: CheckSet) -> StepProgress:
    return StepProgress.of(step.name for step in check_set.steps)


def _outcome_of(result: SetResult) -> SetOutcome:
    failure = result.failure
    failed = None if failure is None else (failure.step.name, failure.reason)
    check_set = result.check_set
    return SetOutcome(check_set.name, result.commit, failed, check_set.visibility)


@dataclass(frozen=True)
class SetSite:
    """``finished`` raises ``set_finished`` for each run that ended and returns whether a trigger
    queued a task for it; ``ended`` hears every run that ended, before ``heard`` and ``finished``
    do; each run holds a slot at ``seat`` from its setup to its last step, running a step the
    system killed again, and its start is timed on ``clock``."""

    tree: CoderTree
    run_step: StepRunner
    publish: Publish
    halted: Callable[[], bool]
    heard: Callable[[SetResult], Awaitable[None]]
    finished: Callable[[SetOutcome], Awaitable[bool]]
    seat: CheckSeat
    images: StepImages
    hidden_files: ReadHiddenFiles
    ended: Callable[[SetResult], Awaitable[None]]
    hidden_variables: ReadHiddenVariables = read_no_hidden_variables
    clock: Clock = field(default=local_now, kw_only=True)


def _refuse_unprepared(name: str, exc: Exception) -> StepFailed:
    reason = word_hidden_files_unprepared(name)
    current_span().error(reason, exc)
    return StepFailed(reason, unstarted_cause="unprepared")


class SetRun:
    """A run runs the set as it is when the run starts, shown as a ``checker`` agent from its
    start to its exit; ``shown`` hears the set's name each time a run shows its progress in the
    verification panel, as it does from its start until :meth:`release_panel`."""

    def __init__(
        self,
        check_set: CheckSet,
        site: SetSite,
        tracing: SetTracing,
        shown: Callable[[str], None],
    ) -> None:
        self._set = check_set
        self._site = site
        self._tracing = tracing
        self._shown = shown
        self._image: StepImage = site.images.choose_image()
        self._progress = _start_progress(check_set)
        self._agent: RunningAgent | None = None
        self._run_due = False
        self._running_set = check_set
        self._shown_in_panel = False
        self._background = Background(f"{check_set.name} set", site.publish)
        self._background.ended = self.start_due
        self._trigger_name = ""
        self._failing_output = ""
        self.failure: StepFailure | None = None

    @property
    def agent_id(self) -> str:
        return set_agent(self._set.name)

    @property
    def running(self) -> bool:
        return self._background.running

    @property
    def agent(self) -> RunningAgent | None:
        return self._agent

    @property
    def running_set(self) -> CheckSet | None:
        """The set the run going took when it started; none while no run is going."""
        return self._running_set if self._background.running else None

    @property
    def due_set(self) -> CheckSet | None:
        """The set the run due will take as it starts; none while no run is due."""
        return self._set if self._run_due else None

    @property
    def panel(self) -> VerificationChanged:
        output = withhold_output(self._set.visibility, self._failing_output)
        return VerificationChanged(steps=self._progress.steps, title=self._set.name, output=output)

    def use(self, check_set: CheckSet) -> None:
        """Run ``check_set`` from its next run on; the run going, if any, ends as it started."""
        self._set = check_set

    def fire(self, trigger: str) -> None:
        """Run the set now, unless a run is going or the session is halted; else once that run ends
        or the halt lifts, as the one run due, fired by the trigger that fired last."""
        self._run_due = True
        self._trigger_name = trigger
        self.start_due()

    def start_due(self) -> None:
        if not self._run_due or self._background.running or self._site.halted():
            return
        self._run_due = False
        self._running_set = self._set
        self._background.start(self._run(self._set, self._trigger_name))

    def release_panel(self) -> None:
        self._shown_in_panel = False

    def cancel(self) -> None:
        self._run_due = False
        self._background.cancel()

    async def stop(self) -> None:
        self._run_due = False
        await self._background.stop()

    async def close(self) -> None:
        """Stop the runs, as :meth:`stop` does, for good: none starts from now on."""
        self._run_due = False
        await self._background.close()

    async def _run(self, check_set: CheckSet, trigger: str) -> None:
        with self._tracing.run(check_set.name):
            self._image = self._site.images.choose_image()
            self._progress = _start_progress(check_set)
            self._shown_in_panel = True
            self._failing_output = ""
            with self._site.images.hold_image(self._image):
                await self._announce(check_set, trigger)

    async def _announce(self, check_set: CheckSet, trigger: str) -> None:
        publish = self._site.publish
        started_at = self._site.clock()
        await publish(AgentStarted(agent_id=self.agent_id, role=CHECKER_ROLE, task_id=STARTUP_TASK))
        self._agent = RunningAgent(
            agent_id=self.agent_id, role=CHECKER_ROLE, task_id=STARTUP_TASK, started_at=started_at
        )
        await self._show()
        reason: AgentExitReason = "killed"
        try:
            reason = await self._check(check_set, trigger)
        finally:
            self._agent = None
            await publish(AgentExited(agent_id=self.agent_id, reason=reason))

    async def _check(self, check_set: CheckSet, trigger: str) -> AgentExitReason:
        publish = self._site.publish
        try:
            commit, ran = await self._verify_base(check_set)
        except asyncio.CancelledError:
            await self._cancel_running()
            await publish(Notice(message=word_set_cancelled(check_set.name)))
            raise
        except TreeFailed as exc:
            message = word_set_unrunnable(check_set.name, str(exc))
            current_span().error(message, exc)
            await publish(ErrorOccurred(code=GIT_FAILED, message=message))
            return "crashed"
        visibility = choose_visibility(check_set.visibility, self._set.visibility)
        ran_as = replace(check_set, visibility=visibility)
        await self._report(
            SetResult(ran_as, commit, trigger, ran.failures, ran.verdicts, ran.unprepared)
        )
        return "finished"

    async def _verify_base(self, check_set: CheckSet) -> tuple[str, StepsRan]:
        tree = self._site.tree
        commit = await tree.base_commit()
        name = check_set.name
        checkout = SetUpCheckout(
            self._image, commit, self.agent_id, name_kept_directory(name), tree.setup
        )
        work = SetUpWork(
            self._make_runner,
            partial(self._verify_steps, check_set),
            lambda root: self._site.seat.hold(choose_set_rank(check_set.visibility)),
        )
        ran = await self._site.images.run_set_up(checkout, work)
        if isinstance(ran, SetupUnpassed):
            return commit, StepsRan((convert_unpassed(ran.step, ran.outcome),))
        return commit, ran

    async def _verify_steps(self, check_set: CheckSet, steps: CheckoutSteps) -> StepsRan:
        match check_set.visibility:
            case "hidden":
                return await self._verify_hidden(check_set, steps)
            case "shown":
                runner = steps.make_runner(steps.image)
                outcomes = await run_to_first_unpassed(
                    check_set.steps, runner, steps.root, self._set_step
                )
                return _judge_steps(check_set.steps, outcomes)
            case unexpected:
                assert_never(unexpected)

    async def _verify_hidden(self, check_set: CheckSet, steps: CheckoutSteps) -> StepsRan:
        runner = self._make_hidden_runner(check_set.name, steps)
        outcomes = await run_every_step(check_set.steps, runner, steps.root, self._set_step)
        return _judge_steps(check_set.steps, outcomes)

    def _make_hidden_runner(self, name: str, steps: CheckoutSteps) -> RunStep:
        """The runner of each step of the hidden set ``name`` in a container of its own, sealed
        with that step's own files and variables alone, whose workroom is dropped when the step
        ends; a step whose files can't be read or written, or whose workroom can't be made, fails
        unstarted."""
        site = self._site

        async def run(step: VerificationStep, root: str) -> StepOutcome:
            try:
                files = await site.hidden_files(name, step)
                variables = site.hidden_variables(name, step)
                hidden = site.images.enter_hidden(steps.image, root, files, variables)
                async with hidden as sealed:
                    return await steps.make_runner(sealed)(step, root)
            except (HiddenFilesUnread, SpecCopyFailed, TreeFailed) as exc:
                return _refuse_unprepared(name, exc)

        return run

    def _make_runner(self, image: StepImage, mode: MountMode, env: RunEnv) -> RunStep:
        site = self._site
        runner = site.images.make_runner(site.run_step, image, mode, env)
        return retry_kills(self._tracing.trace_steps(runner), site.seat.alone, site.publish)

    async def _cancel_running(self) -> None:
        cancelled = self._progress.cancel_running()
        if cancelled != self._progress:
            self._progress = cancelled
            await self._show()

    async def _set_step(self, number: int, status: StepReport) -> None:
        self._progress = self._progress.set(number, show_status(status))
        await self._show()

    async def _report(self, result: SetResult) -> None:
        failure = result.failure
        self.failure = failure
        visibility = result.check_set.visibility
        if failure is not None:
            self._failing_output = withhold_output(visibility, trim_output(failure.reason))
            await self._show()
        await self._site.ended(result)
        holds = result.check_set.effect == "holds_merges"
        if holds:
            await self._site.heard(result)
        found = result.found
        listened = can_raise_triggers(found) and await self._site.finished(_outcome_of(result))
        if not holds and not listened:
            await self._note_failure(result)
        record_result(found)

    async def _note_failure(self, result: SetResult) -> None:
        failure = result.failure
        if failure is None:
            return
        check_set = result.check_set
        steps = [found.step.name for found in result.failures]
        note = word_run_failure(check_set.visibility, check_set.name, steps, failure.reason)
        await self._site.publish(Notice(message=note))

    async def _show(self) -> None:
        if not self._shown_in_panel:
            return
        self._shown(self._set.name)
        await self._site.publish(self.panel)


class SetRuns:
    """The verification panel shows the set whose run showed its progress last, until a task's
    verification takes it over; only a run starting after that takes it back."""

    def __init__(self, sets: Sequence[CheckSet], site: SetSite, tracing: SetTracing) -> None:
        self._site = site
        self._tracing = tracing
        self._runs = {check_set.name: self._new_run(check_set) for check_set in sets}
        self._shown: str | None = None

    def use_sets(self, sets: Sequence[CheckSet]) -> None:
        """Run ``sets`` from now on, each from its next run; a set left out keeps its run."""
        self._runs = {**self._runs, **{s.name: self._run_of(s) for s in sets}}

    def _run_of(self, check_set: CheckSet) -> SetRun:
        run = self._runs.get(check_set.name)
        if run is None:
            return self._new_run(check_set)
        run.use(check_set)
        return run

    def _new_run(self, check_set: CheckSet) -> SetRun:
        return SetRun(check_set, self._site, self._tracing, self._show)

    def run(self, name: str, trigger: str) -> None:
        run = self._runs.get(name)
        if run is not None:
            run.fire(trigger)

    def find_running_set(self, name: str) -> CheckSet | None:
        """The set the run of ``name`` going took, if one is going."""
        run = self._runs.get(name)
        return None if run is None else run.running_set

    def find_due_set(self, name: str) -> CheckSet | None:
        """The set the run of ``name`` due will take, if one is due behind a run going or a
        halt."""
        run = self._runs.get(name)
        return None if run is None else run.due_set

    def restart(self) -> None:
        """Start the runs due that a halt kept from starting, as it lifts."""
        for run in self._runs.values():
            run.start_due()

    def cancel(self, agent_id: str) -> bool:
        found = (run for run in self._runs.values() if run.running and run.agent_id == agent_id)
        run = next(found, None)
        if run is None:
            return False
        run.cancel()
        return True

    def release_panel(self) -> None:
        self._shown = None
        for run in self._runs.values():
            run.release_panel()

    @property
    def panel(self) -> VerificationChanged | None:
        return None if self._shown is None else self._runs[self._shown].panel

    @property
    def agents(self) -> tuple[RunningAgent, ...]:
        return tuple(agent for run in self._runs.values() if (agent := run.agent) is not None)

    @property
    def failures(self) -> Mapping[str, StepFailure]:
        return {name: run.failure for name, run in self._runs.items() if run.failure is not None}

    async def stop(self) -> None:
        await close_all([run.stop for run in self._runs.values()])

    async def close(self) -> None:
        await close_all([run.close for run in self._runs.values()])

    def _show(self, name: str) -> None:
        self._shown = name
