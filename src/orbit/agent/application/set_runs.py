from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.application.check_run import CheckRun, CheckRunSite, CheckWording
from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.closing import close_all
from orbit.agent.application.container_steps import StepImages
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import CoderTree, Publish, RunStep, StepRunner
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.verifier import (
    Failure,
    convert_to_failure,
    record_result,
)
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import (
    CheckSet,
    Killed,
    can_raise_triggers,
    set_failed_note,
    trim_output,
)
from orbit.protocol import Notice, RunningAgent, VerificationChanged

AGENT_PREFIX = "set-"

KEPT_PREFIX = "kept-"


def set_agent(name: str) -> str:
    return f"{AGENT_PREFIX}{name}"


def cancelled_note(name: str) -> str:
    return f"{name} cancelled."


@dataclass(frozen=True)
class SetResult:
    check_set: CheckSet
    commit: str
    trigger: str
    found: Failure | Killed | None

    @property
    def failure(self) -> Failure | None:
        """A step the system killed fails with the line saying so."""
        return convert_to_failure(self.found)


def _outcome_of(result: SetResult) -> SetOutcome:
    failure = result.failure
    failed = None if failure is None else (failure[0].name, failure[1])
    return SetOutcome(result.check_set.name, result.commit, failed)


@dataclass(frozen=True)
class SetSite:
    """``finished`` raises ``set_finished`` for each run that ended and returns whether a trigger
    queued a task for it; each run holds a slot at ``seat`` from its setup to its last step."""

    tree: CoderTree
    run_step: StepRunner
    publish: Publish
    halted: Callable[[], bool]
    heard: Callable[[SetResult], Awaitable[None]]
    finished: Callable[[SetOutcome], Awaitable[bool]]
    seat: CheckSeat
    images: StepImages


class SetRun:
    """A run runs the set as it is when the run starts; ``shown`` hears the set's name each time a
    run shows its progress in the verification panel, as it does from its start until
    :meth:`release_panel`."""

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
        self._check_run = self._new_run(check_set)
        self._run_due = False
        self._shown_in_panel = False
        self._background = Background(f"{check_set.name} set", site.publish)
        self._background.ended = self.start_due
        self._trigger_name = ""
        self._failing_output = ""
        self.failure: Failure | None = None

    @property
    def agent_id(self) -> str:
        return set_agent(self._set.name)

    @property
    def running(self) -> bool:
        return self._background.running

    @property
    def agent(self) -> RunningAgent | None:
        return self._check_run.agent

    @property
    def panel(self) -> VerificationChanged:
        return VerificationChanged(
            steps=self._check_run.progress.steps, title=self._set.name, output=self._failing_output
        )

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
        self._background.start(self._run(self._trigger_name))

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

    async def _run(self, trigger: str) -> None:
        check_set = self._set
        with self._tracing.run(check_set.name):
            self._image = self._site.images.choose_image()
            self._check_run = self._new_run(check_set)
            self._shown_in_panel = True
            self._failing_output = ""

            async def check() -> SetResult:
                commit, found = await self._verify_base()
                return SetResult(check_set, commit, trigger, found)

            wording = CheckWording(cancelled_note(check_set.name), check_set.name)
            with self._site.images.hold_image(self._image):
                await self._check_run.run(check, self._report, wording)

    async def _verify_base(self) -> tuple[str, Failure | Killed | None]:
        tree = self._site.tree
        commit = await tree.base_commit()
        images = self._site.images
        self._image = await images.add_kept_directory(self._image, f"{KEPT_PREFIX}{self._set.name}")
        checkout = images.make_checkout(self._image, commit, self.agent_id)
        async with checkout as root:
            return commit, await self._check_run.verify(root, tree.setup)

    def _new_run(self, check_set: CheckSet) -> CheckRun:
        images = self._site.images
        run_step = self._site.run_step
        env = images.make_run_env()

        def run_checks() -> RunStep:
            return self._tracing.steps(images.make_runner(run_step, self._image, env=env))

        def set_up() -> RunStep:
            return self._tracing.steps(images.make_runner(run_step, self._image, "writable", env))

        site = CheckRunSite(run_checks, self._site.publish, self._site.seat, set_up)
        return CheckRun(self.agent_id, check_set.steps, site, self._show)

    async def _report(self, result: SetResult) -> None:
        failure = result.failure
        self.failure = failure
        if failure is not None:
            _, output = failure
            self._failing_output = trim_output(output)
            await self._show()
        holds = result.check_set.effect == "holds_merges"
        if holds:
            await self._site.heard(result)
        found = result.found
        listened = can_raise_triggers(found) and await self._site.finished(_outcome_of(result))
        if not holds and not listened:
            await self._note_failure(failure)
        record_result(found)

    async def _note_failure(self, failure: Failure | None) -> None:
        if failure is None:
            return
        step, output = failure
        note = set_failed_note(self._set.name, step.name, output)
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
    def failures(self) -> Mapping[str, Failure]:
        return {name: run.failure for name, run in self._runs.items() if run.failure is not None}

    async def stop(self) -> None:
        await close_all([run.stop for run in self._runs.values()])

    async def close(self) -> None:
        await close_all([run.close for run in self._runs.values()])

    def _show(self, name: str) -> None:
        self._shown = name
