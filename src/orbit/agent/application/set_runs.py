"""The named sets' runs: a set a trigger names with ``checks = "<set>"`` runs in the background,
in a read-only snapshot of the base's latest commit set up with the tree's setup, never in the
coder's tree (decision 13), so it never races with an agent there. A run whose steps run in
containers from the habitat's digest runs in a checkout of that commit made from the mirror
instead, as a container reaches no git but the mirror's and writes nothing of the repository's.

A run shows in the verification panel under its set's name, with the steps' states the startup
check shows, until a task's verification takes the panel over for the rest of that run, and in
the agents pane as a ``checker`` that can be cancelled. A trigger firing while its set runs
queues one more run, on the base's latest commit as it starts once that run ends; firings
meanwhile fold into it. As for the startup check, a halt cancels the runs, and the runs queued
with them, and a firing while halted runs once the halt lifts.

A run that fails shows the failing step's output, trimmed, in the panel, if it still has it,
until the set's next run starts or another set's run or a task's verification takes the panel,
and keeps its failure. How a run of a set that holds merges came out, on which commit, is told
to the site's ``heard``, which holds merges while it fails. Every run that ends, passed or
failed, of whichever set, raises ``set_finished`` through the site's ``finished``, which says
whether its triggers queued a task; a run cancelled, one git couldn't start, or one that failed as
the system killed a step every time, the machine's failure rather than the code's, raises
nothing.
A reporting set's failure that no trigger queued a task for adds a notice, quoting the output, as
:func:`~orbit.agent.domain.verification.set_failed_note` words it, so the output stays at hand
however the panel moves on; one a trigger queued a task for adds none, as the task carries the
output.
Each run is traced in an ``orbit.check_set`` span, as :class:`SetTracing` says.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field

from orbit.agent.application.check_run import CheckRun, CheckRunSite, CheckWording
from orbit.agent.application.check_slots import UNCAPPED, CheckSeat
from orbit.agent.application.closing import close_all
from orbit.agent.application.container_steps import StepImages
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import CoderTree, Publish, RunStep, StepRunner
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.snapshots import snapshot_of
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
"""What the id of the agent a set's run shows as starts with, before the set's name."""


def set_agent(name: str) -> str:
    """The id of the agent a run of the set ``name`` shows as."""
    return f"{AGENT_PREFIX}{name}"


def cancelled_note(name: str) -> str:
    """The notice saying a run of the set ``name`` was cancelled."""
    return f"{name} cancelled."


@dataclass(frozen=True)
class SetResult:
    """How a run of ``check_set``, which the trigger named ``trigger`` fired, came out on
    ``commit``, the base's latest as it started: what it ``found``, its failure or the step the
    system killed, if it failed."""

    check_set: CheckSet
    commit: str
    trigger: str
    found: Failure | Killed | None

    @property
    def failure(self) -> Failure | None:
        """Its failure, with its output, if it failed: a step killed fails with the line saying
        so."""
        return convert_to_failure(self.found)


async def _unheard(result: SetResult) -> None:
    """Hear nothing of ``result``."""


async def _unlistened(outcome: SetOutcome) -> bool:
    """Raise nothing for ``outcome``; returns that no trigger queued a task."""
    return False


def _outcome_of(result: SetResult) -> SetOutcome:
    """How the run ``result`` tells of came out, as ``set_finished`` is raised for it."""
    failure = result.failure
    failed = None if failure is None else (failure[0].name, failure[1])
    return SetOutcome(result.check_set.name, result.commit, failed)


@dataclass(frozen=True)
class SetSite:
    """Where and how the sets run: in snapshots of ``tree``'s base, each step through
    ``run_step``, publishing with ``publish``, while ``halted`` says the session isn't; ``heard``
    hears how each run of a set that holds merges came out, ``finished`` raises
    ``set_finished`` for each run that ended, returning whether a trigger queued a task for it,
    and each run holds a check run's slot at ``seat`` from its setup to its last step; its steps
    run where ``images`` says as it starts, its setup's writing the snapshot, or the mirror's
    checkout ``images`` makes in its place for steps run from a digest, which ``images`` holds
    while the run lasts."""

    tree: CoderTree
    run_step: StepRunner
    publish: Publish
    halted: Callable[[], bool]
    heard: Callable[[SetResult], Awaitable[None]] = _unheard
    finished: Callable[[SetOutcome], Awaitable[bool]] = _unlistened
    seat: CheckSeat = UNCAPPED
    images: StepImages = field(default_factory=StepImages)


class SetRun:
    """Runs ``check_set``'s steps at ``site``, one run at a time, each traced with ``tracing``,
    the set as it is when the run starts (see :meth:`use`); ``shown`` hears the set's name each
    time a run shows its progress in the verification panel, which a run does from its start
    until :meth:`release_panel`. :attr:`failure` is the last run's failure, with its output, if
    it failed."""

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
        self._image: StepImage = (
            site.images.choose_image()
        )  # Where the run going, or the last, runs.
        self._check_run = self._new_run(check_set)
        self._due = False  # Whether a run waits for the one running, or a halt, to end.
        self._showing = False  # Whether the run going still shows in the panel.
        self._background = Background(f"{check_set.name} set", site.publish)
        self._background.ended = self.start_due
        self._trigger = ""  # The trigger that fired the run due or going, by name.
        self._output = ""  # The failing step's output, trimmed, once the run going failed.
        self.failure: Failure | None = None

    @property
    def agent_id(self) -> str:
        """The id of the agent its runs show as."""
        return set_agent(self._set.name)

    @property
    def running(self) -> bool:
        return self._background.running

    @property
    def agent(self) -> RunningAgent | None:
        """The run as a running agent, between publishing its start and its exit."""
        return self._check_run.agent

    @property
    def panel(self) -> VerificationChanged:
        """What it shows in the verification panel: its steps' progress, under its name, with
        the failing step's output once a run failed."""
        return VerificationChanged(
            steps=self._check_run.progress.steps, title=self._set.name, output=self._output
        )

    def use(self, check_set: CheckSet) -> None:
        """Run ``check_set``, the set of the same name, from its next run on: its steps, and
        what its failure does; the run going, if any, ends as it started."""
        self._set = check_set

    def fire(self, trigger: str) -> None:
        """Run the set, as the trigger named ``trigger`` fired: now, unless a run is going or
        the session is halted; else once that run ends or the halt lifts, as the one run due,
        fired by the trigger that fired last."""
        self._due = True
        self._trigger = trigger
        self.start_due()

    def start_due(self) -> None:
        """Start the run due, if one is, unless one is going or the session is halted."""
        if not self._due or self._background.running or self._site.halted():
            return
        self._due = False
        self._background.start(self._run(self._trigger))

    def release_panel(self) -> None:
        """A task's verification takes the panel over: the run going, if any, shows no more of
        its progress there."""
        self._showing = False

    def cancel(self) -> None:
        """Cancel the run going, if any, and the run due after it."""
        self._due = False
        self._background.cancel()

    async def stop(self) -> None:
        """Cancel the run going, if any, and the run due after it, and wait for it to stop."""
        self._due = False
        await self._background.stop()

    async def close(self) -> None:
        """Stop the runs, as :meth:`stop` does, for good: none starts from now on."""
        self._due = False
        await self._background.close()

    async def _run(self, trigger: str) -> None:
        check_set = self._set
        with self._tracing.run(check_set.name):
            self._image = self._site.images.choose_image()
            self._check_run = self._new_run(check_set)
            self._showing = True
            self._output = ""

            async def check() -> SetResult:
                commit, found = await self._in_snapshot(check_set)
                return SetResult(check_set, commit, trigger, found)

            wording = CheckWording(cancelled_note(check_set.name), check_set.name)
            with self._site.images.hold_image(self._image):
                await self._check_run.run(check, self._report, wording)

    async def _in_snapshot(self, check_set: CheckSet) -> tuple[str, Failure | Killed | None]:
        """Run ``check_set``'s steps in a snapshot of the base's latest commit, or a checkout of
        it from the mirror, as :meth:`_enter_base` says, set up with the tree's setup, if it has
        one; returns that commit and the first failure, or the step the system killed."""
        tree = self._site.tree
        commit = await tree.base_commit()
        async with self._enter_base(commit) as root:
            return commit, await self._check_run.verify(root, tree.setup)

    def _enter_base(self, commit: str) -> AbstractAsyncContextManager[str]:
        """Where the run going runs at ``commit``: in a checkout made from the mirror, named as
        its agent, when its steps run from a digest; else in a snapshot of the tree."""
        checkout = self._site.images.make_checkout(self._image, commit, self.agent_id)
        if checkout is not None:
            return checkout
        return snapshot_of(self._site.tree, commit, self._site.publish)

    def _new_run(self, check_set: CheckSet) -> CheckRun:
        """A run of ``check_set``'s steps, where the site's images said as it started, each
        timed as a child of the run's span, the current one, its setup mounting its checkout
        writable, its setup and checks sharing the variables found for the run."""
        images = self._site.images
        image = self._image
        run_step = self._site.run_step
        env = images.make_run_env()

        def run_checks() -> RunStep:
            return self._tracing.steps(images.make_runner(run_step, image, env=env))

        def set_up() -> RunStep:
            return self._tracing.steps(images.make_runner(run_step, image, "writable", env))

        site = CheckRunSite(run_checks, self._site.publish, self._site.seat, set_up)
        return CheckRun(self.agent_id, check_set.steps, site, self._show)

    async def _report(self, result: SetResult) -> None:
        """Keep how the run came out, as ``result`` says, and tell of it: a failure's output in
        the panel, a holding set's outcome to the site's ``heard``, the run's end as
        ``set_finished`` unless the system killed a step, and a reporting set's failure no
        trigger queued a task for in a notice; then record it on the run's span."""
        failure = result.failure
        self.failure = failure
        if failure is not None:
            _, output = failure
            self._output = trim_output(output)
            await self._show()
        holds = result.check_set.effect == "holds_merges"
        if holds:
            await self._site.heard(result)
        found = result.found
        listened = can_raise_triggers(found) and await self._site.finished(_outcome_of(result))
        if not holds and not listened:
            await self._note_failure(failure)
        # Only once it's reported, so a run cancelled meanwhile names no failed step.
        record_result(found)

    async def _note_failure(self, failure: Failure | None) -> None:
        """Add the notice of a reporting set's ``failure``, quoting its output, if it failed."""
        if failure is None:
            return
        step, output = failure
        note = set_failed_note(self._set.name, step.name, output)
        await self._site.publish(Notice(message=note))

    async def _show(self) -> None:
        if not self._showing:
            return
        self._shown(self._set.name)
        await self._site.publish(self.panel)


_NO_TRACING = SetTracing()


class SetRuns:
    """The runs of the named ``sets`` at ``site``, a :class:`SetRun` each, traced with
    ``tracing``, until :meth:`use_sets` gives others. The verification panel shows the set whose
    run showed its progress last, until a task's verification takes it over; only a run starting
    after that takes it back."""

    def __init__(
        self, sets: Sequence[CheckSet], site: SetSite, tracing: SetTracing = _NO_TRACING
    ) -> None:
        self._site = site
        self._tracing = tracing
        self._runs = {check_set.name: self._new_run(check_set) for check_set in sets}
        self._shown: str | None = None  # The set whose run has the panel, if one has.

    def use_sets(self, sets: Sequence[CheckSet]) -> None:
        """Run ``sets`` from now on, as triggers name them: a set run here already runs as it's
        given from its next run on (see :meth:`SetRun.use`), and a new one gets a run of its
        own. A set left out keeps its run."""
        self._runs = {**self._runs, **{s.name: self._run_of(s) for s in sets}}

    def _run_of(self, check_set: CheckSet) -> SetRun:
        """The run of ``check_set``: the run of its name, running it from now on, or a new one
        if there's none."""
        run = self._runs.get(check_set.name)
        if run is None:
            return self._new_run(check_set)
        run.use(check_set)
        return run

    def _new_run(self, check_set: CheckSet) -> SetRun:
        """A new run of ``check_set``."""
        return SetRun(check_set, self._site, self._tracing, self._show)

    def run(self, name: str, trigger: str) -> None:
        """Run the set ``name``, as the trigger named ``trigger`` fired, as :meth:`SetRun.fire`
        says; nothing if there's no such set."""
        run = self._runs.get(name)
        if run is not None:
            run.fire(trigger)

    def restart(self) -> None:
        """Start the runs due that a halt kept from starting, as it lifts."""
        for run in self._runs.values():
            run.start_due()

    def cancel(self, agent_id: str) -> bool:
        """Cancel the run going that shows as agent ``agent_id``, and the run due after it;
        returns whether one was going."""
        found = (run for run in self._runs.values() if run.running and run.agent_id == agent_id)
        run = next(found, None)
        if run is None:
            return False
        run.cancel()
        return True

    def release_panel(self) -> None:
        """A task's verification takes the panel over, until a run starts again: the runs going
        show no more of their progress there."""
        self._shown = None
        for run in self._runs.values():
            run.release_panel()

    @property
    def panel(self) -> VerificationChanged | None:
        """What the runs show in the verification panel; none while none has it."""
        return None if self._shown is None else self._runs[self._shown].panel

    @property
    def agents(self) -> tuple[RunningAgent, ...]:
        """The runs going, as running agents, in the sets' order."""
        return tuple(agent for run in self._runs.values() if (agent := run.agent) is not None)

    @property
    def failures(self) -> Mapping[str, Failure]:
        """The failure of each set whose last run failed, with its output, by name."""
        return {name: run.failure for name, run in self._runs.items() if run.failure is not None}

    async def stop(self) -> None:
        """Stop every run, as :meth:`SetRun.stop` does, and wait for them to stop."""
        await close_all([run.stop for run in self._runs.values()])

    async def close(self) -> None:
        """Stop every run for good, as :meth:`SetRun.close` does."""
        await close_all([run.close for run in self._runs.values()])

    def _show(self, name: str) -> None:
        self._shown = name
