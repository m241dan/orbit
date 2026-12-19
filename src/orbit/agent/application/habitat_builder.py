"""Building a workspace's habitat: its image built from a checkout at the base commit, the
agent slice added onto it, and the result proven by running ``[setup]`` and the task checks in
fresh containers of the slice, holding a check slot, then the proof stored and the record
proven or broken, saved and published.

One build runs at a time per workspace, in the background with no span current, and at most
one more waits in its queue, run once the running one ends; the builder is the single owner of
whether a build runs, starting one or queuing it behind the running one, newest reason winning.
A builder's proposal is built, sliced and proven in its caller's task, from a checkout holding
its files, taking its turn with those builds; its record is only published building and proving
meanwhile, and put back as it was, as whoever proposed it decides what becomes of it.
Every container and checkout a build makes is gone when it ends, however it ends, cancellation
and closing included. Once a build ends, and once a proposal's ends without landing, the
workspace's images but those the habitat, the bootstrap slices and the runs going use are
removed.
"""

import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial
from typing import Final

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.cleanups import clean_up
from orbit.agent.application.container_steps import (
    StepContainer,
    find_no_env,
    run_step_in_container,
)
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import HabitatDetection, read_habitat_inputs
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    RuntimeFailed,
    SessionStore,
    StepRunner,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.build_progress import (
    ProgressThrottle,
    Throttled,
    end_phase,
    find_flush_time,
    flush_held,
    pass_line,
)
from orbit.agent.domain.containers import WORKSPACE_LABEL, BuildSpec, MountMode, RunNetwork
from orbit.agent.domain.habitat_proofs import (
    NoProofSteps,
    ProofMounts,
    ProofStart,
    ProofSteps,
    StepRun,
    build_proof_spec,
    choose_checkout_modes,
    choose_proof_steps,
    choose_test_access,
    end_proof,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import (
    BuildActivity,
    HabitatRecord,
    ProvenBuild,
    break_habitat,
    is_built_on_open,
    prove,
    start_building,
    start_proving,
    word_failure,
    word_phase_failure,
    word_save_failure,
)
from orbit.agent.domain.run_images import choose_kept_images
from orbit.agent.domain.verification import StepPassed, VerificationStep
from orbit.execution.cancelling import stop, waited_out
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import Event, HabitatPhase, HabitatProgress
from orbit.tracing import (
    AttributeKey,
    NoTelemetry,
    Span,
    SpanName,
    Telemetry,
    no_span,
)

OPENED: Final = "opened"
"""The reason for a build started as its workspace opens."""

ASKED: Final = "asked by the owner"
"""The reason for a build the owner asked for, with ``BuildHabitat``."""

PROPOSED: Final = "proposed by the builder"
"""The reason for a build of the habitat builder's proposal."""

_PHASE_OUTCOMES: dict[HabitatPhase, str] = {
    "build": AttributeKey.HABITAT_BUILD_OUTCOME,
    "slice": AttributeKey.HABITAT_SLICE_OUTCOME,
    "prove": AttributeKey.HABITAT_PROOF_OUTCOME,
}
"""The attribute each phase's outcome is recorded under on its build's span."""


@dataclass(frozen=True)
class HabitatCheckouts:
    """The ``checkouts`` a workspace's habitat is built and proven in, made from its mirror at
    ``mirror``."""

    checkouts: Checkouts
    mirror: str


@dataclass(frozen=True)
class BuilderSite:
    """Where a habitat is built and proven: at the workspace's ``run`` site, whose runtime
    builds it, whose held digests are kept from removal, and which limits each proof
    container's memory and labels it, its slice from ``tools_image``, in checkouts
    ``checkouts`` makes from the workspace's mirror at ``mirror``, reading the base commit and
    the inputs from ``tree``, each proof step run by ``run_step``, holding a check slot at
    ``seat``; each build and proof step on the workspace's run network, with the variables
    ``find_env`` gives as it starts, those sending its traffic through the gateway's proxy, as
    build arguments for a build, none by default."""

    run: RunSite
    tools_image: str
    checkouts: NumberedCheckouts
    mirror: str
    tree: CoderTree
    run_step: StepRunner
    seat: CheckSeat
    find_env: Callable[[], Awaitable[Mapping[str, str]]] = find_no_env


@dataclass(frozen=True)
class BuilderParts:
    """What a builder uses: the ``workspace_id`` it builds for, the ``site`` it builds at,
    the ``detection`` owning the record, the project's ``[habitat]`` table, ``config``, the
    ``task_checks`` that prove it now, the ``store`` its proofs are kept in, if any, what
    ``post``\\s its progress, the ``clock`` its progress is throttled by, the
    ``telemetry`` each build is traced with, what ``sleep``\\s until a line held back is due,
    and the ``bootstrap_slices`` remembered now, whose images are never removed."""

    workspace_id: str
    site: BuilderSite
    detection: HabitatDetection
    config: HabitatConfig | None
    task_checks: Callable[[], Sequence[VerificationStep]]
    store: SessionStore | None
    post: Callable[[Event], None]
    clock: Callable[[], datetime]
    telemetry: Telemetry = field(default_factory=NoTelemetry)
    sleep: Sleep = sleep_for
    bootstrap_slices: Callable[[], Collection[str]] = frozenset


@dataclass(frozen=True)
class _Images:
    """The ``habitat`` image a build made and the ``slice`` added onto it, by their ids."""

    habitat: str
    slice: str


@dataclass(frozen=True)
class ProposedBuild:
    """A proposal to build: the ``checkout`` holding its files, made at ``base``, and the
    ``record`` it would make, whose confirmed verify steps prove it while the repository has no
    task checks."""

    checkout: str
    base: str
    record: HabitatRecord


@dataclass(frozen=True)
class BuildFailed:
    """A build of a proposal that failed, as ``failure`` says."""

    failure: str


async def _ignore_break(record: HabitatRecord) -> None:
    """Do nothing about ``record``, broken."""


class _PhaseFailed(Exception):
    """A phase of the build failed: ``failure`` says which, and why."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


class _ProgressLines:
    """Posts a build's lines of progress for the workspace ``parts.workspace_id`` with
    ``parts.post``, throttled by the time ``parts.clock`` tells, one throttle across its
    phases, a line held back posted once it's due, after ``parts.sleep``: the owner of the
    timer that posts it."""

    def __init__(self, parts: BuilderParts) -> None:
        self._workspace_id = parts.workspace_id
        self._post = parts.post
        self._clock = parts.clock
        self._sleep = parts.sleep
        self._throttle = ProgressThrottle()
        self._timer: asyncio.Task[None] | None = None

    def send(self, phase: HabitatPhase, line: str) -> None:
        """Post ``line`` of ``phase``, unless the throttle holds it back; one held back is
        posted once it's due, unless a newer line or the phase's end beats it."""
        progress = HabitatProgress(workspace_id=self._workspace_id, phase=phase, line=line)
        self._take(pass_line(self._throttle, progress, self._clock()))
        if self._throttle.held is not None and (self._timer is None or self._timer.done()):
            self._timer = asyncio.create_task(self._flush_when_due())

    async def end(self) -> None:
        """Stop the timer, then post the line the throttle held back, the last of a phase that
        ends."""
        await self.stop()
        self._take(end_phase(self._throttle))

    async def stop(self) -> None:
        """Stop the timer, if one runs, and wait for it to end."""
        if self._timer is not None:
            await stop(self._timer)
            self._timer = None

    async def _flush_when_due(self) -> None:
        """Post the line held back once it's due, waiting again while a newer one is held."""
        while (due := find_flush_time(self._throttle)) is not None:
            await self._sleep(max(due - self._clock(), timedelta()))
            self._take(flush_held(self._throttle, self._clock()))

    def _take(self, throttled: Throttled) -> None:
        self._throttle = throttled.throttle
        if throttled.sent is not None:
            self._post(throttled.sent)


class HabitatBuilder:
    """Builds, slices and proves the workspace's habitat from the parts in ``parts``, one build
    at a time, at most one more queued behind it: the single owner of its builds, which it runs
    in the background, a crash of one posted with ``parts.post``."""

    def __init__(self, parts: BuilderParts) -> None:
        self._parts = parts
        self._site = parts.site
        self._lines = _ProgressLines(parts)
        self._queued: str | None = None  # Why the build queued behind the running one is run.
        self._running = Background("habitat build", self._publish)
        self._turn = asyncio.Lock()  # Held by the build running, the background's or a proposal's.
        # Told of each build started in the background that ends broken.
        self.on_broken: Callable[[HabitatRecord], Awaitable[None]] = _ignore_break

    @property
    def activity(self) -> BuildActivity:
        """Whether a build runs now, in the background or of a proposal, or one was just
        started in the background, before its task first runs."""
        return "building" if self._running.running or self._turn.locked() else "idle"

    def start(self, reason: str) -> None:
        """Start a build for ``reason`` in the background, or, while one runs, queue it to run
        once that one ends, in place of any queued already, so the newest is built. Nothing
        once closed."""
        if self.activity == "building":
            self._queued = reason
            return
        self._running.start(self._run(reason))

    async def open(self) -> None:
        """Detect the habitat, then start building it if it's built as its workspace opens."""
        detection = self._parts.detection
        await detection.detect()
        record = detection.record
        if record is not None and is_built_on_open(record):
            self.start(OPENED)

    async def close(self) -> None:
        """Stop the build running in the background, if any, and start none from now on."""
        await self._running.close()

    async def _publish(self, event: Event) -> None:
        """Post ``event``, a build's crash."""
        self._parts.post(event)

    async def _run(self, reason: str) -> None:
        """Build, slice and prove the detected habitat, for ``reason``, in a span of its own,
        saving and publishing the record as it goes, then the build queued meanwhile, if any,
        as :meth:`start` says. A store that fails ends the build, the failure recorded on the
        span and the record broken by it published unsaved."""
        async with self._turn:
            record = self._parts.detection.record
            assert record is not None  # Only a habitat detected is built.
            ended = await self._build_once(record, reason)
        if ended.state == "broken":
            await self.on_broken(ended)
        queued = self._queued
        if queued is not None:
            self._queued = None
            await self._run(queued)

    async def _build_once(self, record: HabitatRecord, reason: str) -> HabitatRecord:
        """The record ``record`` comes to built for ``reason``, no line timer left running."""
        try:
            return await self._build_traced(record, reason)
        finally:
            await waited_out(self._lines.stop())

    async def build_proposal(self, proposed: ProposedBuild) -> ProvenBuild | BuildFailed:
        """The build of ``proposed``'s checkout, sliced and proven, or why it failed, in a span
        of its own, once the build running, if any, has ended; the habitat's record published
        building and proving meanwhile, unsaved, then put back as it was. A build queued
        meanwhile starts once it ends. Raises :class:`StoreFailed` when its proof can't be
        stored."""
        try:
            async with self._turn:
                return await self._build_proposal_traced(proposed)
        finally:
            await waited_out(self._lines.stop())
            self._start_queued()

    def _start_queued(self) -> None:
        """Start the build queued, if any, unless one runs in the background, which runs it."""
        queued = self._queued
        if queued is not None and not self._running.running:
            self._queued = None
            self._running.start(self._run(queued))

    async def _build_proposal_traced(self, proposed: ProposedBuild) -> ProvenBuild | BuildFailed:
        """The build of ``proposed``, or why it failed, in a span of its own."""
        attributes = {
            AttributeKey.WORKSPACE_ID: self._parts.workspace_id,
            AttributeKey.HABITAT_BUILD_REASON: PROPOSED,
        }
        with self._parts.telemetry.span(SpanName.HABITAT_BUILD, attributes) as span:
            built = await self._build_proposal(proposed, span)
            state = "broken" if isinstance(built, BuildFailed) else "proven"
            span.set(**{AttributeKey.HABITAT_STATE: state})
            return built

    async def _build_proposal(
        self, proposed: ProposedBuild, span: Span
    ) -> ProvenBuild | BuildFailed:
        """The build of ``proposed``, or why it failed, recording each phase's outcome on
        ``span``, the habitat's record shown building and proving, then put back."""
        detection = self._parts.detection
        before = detection.record or proposed.record
        await detection.show(start_building(before))
        try:
            build = partial(self._build_in, proposed.checkout, proposed.record)
            images = await self._make_images_with(build, span)
            await detection.show(start_proving(before))
            return await self._prove_stored(images, proposed.base, proposed.record.verify, span)
        except _PhaseFailed as failed:
            return BuildFailed(failed.failure)
        finally:
            await detection.show(before)

    async def _build_traced(self, record: HabitatRecord, reason: str) -> HabitatRecord:
        """The record ``record`` comes to, built for ``reason`` in a span of its own, the
        images it superseded removed as it ends."""
        attributes = {
            AttributeKey.WORKSPACE_ID: self._parts.workspace_id,
            AttributeKey.HABITAT_BUILD_REASON: reason,
        }
        with no_span(), self._parts.telemetry.span(SpanName.HABITAT_BUILD, attributes) as span:
            ended = await self._build_saved(record, span)
            await self._remove_superseded()
            return ended

    async def _build_saved(self, record: HabitatRecord, span: Span) -> HabitatRecord:
        """The record ``record`` comes to once built, recording its state on ``span``; or, when
        a store fails, broken by it, published unsaved, the failure recorded on ``span``."""
        try:
            ended = await self._build(record, span)
        except StoreFailed as exc:
            failure = word_save_failure(str(exc))
            span.error(failure, exc)
            return await self._break_unsaved(record, failure)
        span.set(**{AttributeKey.HABITAT_STATE: ended.state})
        return ended

    async def remove_superseded(self) -> None:
        """Remove the workspace's images the habitat, the bootstrap slices and runs don't use,
        as a proposal's build ends without landing, a failure recorded on the span current;
        nothing while a build runs, as its end removes them."""
        if self._turn.locked():
            return
        async with self._turn:
            await self._remove_superseded()

    async def _remove_superseded(self) -> None:
        """Remove the workspace's images but those :func:`choose_kept_images` keeps with the
        habitat's record, the bootstrap slices and the digests the site's runs hold, a failure
        recorded on the span current."""
        parts = self._parts
        record = parts.detection.record
        held = self._site.run.held.held
        keep = choose_kept_images(record, parts.bootstrap_slices(), held)
        await clean_up(self._remove_images(keep))

    async def _remove_images(self, keep: frozenset[str]) -> None:
        """Remove the workspace's images but ``keep``."""
        await self._site.run.runtime.remove_images(self._parts.workspace_id, keep)

    async def _break_unsaved(self, record: HabitatRecord, failure: str) -> HabitatRecord:
        """The habitat's record, else ``record``, broken by ``failure``, a store's, published
        unsaved, so whoever follows the build sees it end."""
        detection = self._parts.detection
        broken = break_habitat(detection.record or record, failure)
        await detection.show(broken)
        return broken

    async def _build(self, record: HabitatRecord, span: Span) -> HabitatRecord:
        """The record ``record`` comes to once built, sliced and proven, or broken by the
        phase or step that failed, recording each phase's outcome and the digests on ``span``.
        Raises :class:`StoreFailed` when the record or proof can't be saved."""
        building = start_building(record)
        await self._parts.detection.change(building)
        try:
            base = await self._run_phase("build", span, self._site.tree.base_commit)
            images = await self._make_images(building, base, span)
        except _PhaseFailed as failed:
            return await self._end(break_habitat(building, failed.failure))
        span.set(
            **{
                AttributeKey.HABITAT_DIGEST: images.habitat,
                AttributeKey.HABITAT_SLICE_DIGEST: images.slice,
            }
        )
        proving = start_proving(building)
        await self._parts.detection.change(proving)
        return await self._end(await self._prove_images(proving, images, base, span))

    async def _make_images(self, record: HabitatRecord, base: str, span: Span) -> _Images:
        """The habitat image built from ``record``'s Dockerfile at ``base``, and the slice
        added onto it. Raises :class:`_PhaseFailed` naming the phase that failed."""
        return await self._make_images_with(partial(self._build_image, record, base), span)

    async def _make_images_with(self, build: Callable[[], Awaitable[str]], span: Span) -> _Images:
        """The habitat image ``build`` makes, and the slice added onto it. Raises
        :class:`_PhaseFailed` naming the phase that failed."""
        habitat = await self._run_phase("build", span, build)
        site = self._site
        labels = self._make_labels()
        sliced = await self._run_phase(
            "slice",
            span,
            lambda: site.run.runtime.add_slice(
                habitat, site.tools_image, labels, self._make_sender("slice")
            ),
        )
        return _Images(habitat, sliced)

    async def _build_image(self, record: HabitatRecord, base: str) -> str:
        """The id of the image built from ``record``'s Dockerfile in a checkout at ``base``,
        dropped once the build ends."""
        assert record.dockerfile_path is not None  # Only a habitat with one is built.
        async with self._site.checkouts.enter(base, "build") as checkout:
            return await self._build_in(checkout, record)

    async def _build_in(self, checkout: str, record: HabitatRecord) -> str:
        """The id of the image built from ``record``'s Dockerfile in ``checkout``, on the
        workspace's run network, with the site's variables as build arguments, found first,
        which readies the gateway and what its proxy allows."""
        assert record.dockerfile_path is not None  # Only a habitat with one is built.
        site = self._site
        spec = BuildSpec(
            checkout,
            record.dockerfile_path,
            record.target,
            self._make_labels(),
            RunNetwork(self._parts.workspace_id),
            await site.find_env(),
        )
        return await site.run.runtime.build(spec, self._make_sender("build"))

    async def _prove_images(
        self, record: HabitatRecord, images: _Images, base: str, span: Span
    ) -> HabitatRecord:
        """``record`` proven on ``images``, built at ``base``, or broken by the step that
        failed, its proof stored either way. Raises :class:`StoreFailed` when the proof can't
        be stored."""
        try:
            build = await self._prove_stored(images, base, record.verify, span)
        except _PhaseFailed as failed:
            return break_habitat(record, failed.failure)
        return prove(record, build, self._parts.clock())

    async def _prove_stored(
        self, images: _Images, base: str, verify: tuple[VerificationStep, ...], span: Span
    ) -> ProvenBuild:
        """The build of ``images`` at ``base`` proven as :meth:`_prove` proves it, its proof
        stored either way. Raises :class:`_PhaseFailed` for the step that failed, and
        :class:`StoreFailed` when the proof can't be stored."""
        start = ProofStart(images.slice, base, self._parts.clock())
        try:
            build = await self._run_phase("prove", span, lambda: self._prove(images, base, verify))
        except _PhaseFailed as failed:
            await self._store_proof(start, failed.failure)
            raise
        await self._store_proof(start, None)
        return build

    async def _prove(
        self, images: _Images, base: str, verify: tuple[VerificationStep, ...]
    ) -> ProvenBuild:
        """The build of ``images`` at ``base``, proven by the steps that prove it now, the task
        checks, else the confirmed ``verify`` steps, each run in a fresh container, holding a
        check slot. Raises :class:`_PhaseFailed` when there are none, or for the first that
        fails."""
        setup = self._site.tree.setup
        proof = choose_proof_steps(setup, self._parts.task_checks(), verify)
        if isinstance(proof, NoProofSteps):
            raise _PhaseFailed(proof.message)
        async with self._site.seat.hold():
            await self._run_proof(images.slice, base, proof, choose_checkout_modes(proof, setup))
        inputs = await self._read_inputs(base)
        return ProvenBuild(images.habitat, images.slice, base, inputs, verify)

    async def _run_proof(
        self, image: str, base: str, proof: ProofSteps, modes: tuple[MountMode, ...]
    ) -> None:
        """Run ``proof``'s steps in order, each in a container of the slice ``image`` mounting
        a checkout at ``base`` as ``modes`` say, dropped once they end, all with the site's
        variables, found once first, and the test Podman if the project's ``[habitat]`` table
        asks for it. Raises :class:`_PhaseFailed` for the first that fails, and
        :class:`RuntimeFailed` when the variables can't be found."""
        site = self._site
        variables = await site.find_env()
        access = choose_test_access(self._parts.config)
        run = StepRun(
            self._parts.workspace_id, site.run.orbit_id, site.run.memory, variables, access
        )
        async with site.checkouts.enter(base, "proof") as checkout:
            for step, mode in zip(proof.steps, modes, strict=True):
                mounts = ProofMounts(checkout, site.mirror, mode)
                await self._run_proof_step(run, image, step, mounts)

    async def _run_proof_step(
        self, run: StepRun, image: str, step: VerificationStep, mounts: ProofMounts
    ) -> None:
        """Run ``step`` as ``run`` says in a fresh container of ``image`` with ``mounts``,
        stopped once it ends, sending its output as progress. Raises :class:`_PhaseFailed` when
        it fails."""
        self._lines.send("prove", f"Running {step.name}")
        site = self._site
        spec = build_proof_spec(run, image, mounts)
        container = StepContainer(site.run.runtime, spec, mounts.checkout)
        outcome = await run_step_in_container(container, step, site.run_step)
        for line in outcome.output.splitlines():
            self._lines.send("prove", line)
        if not isinstance(outcome, StepPassed):
            raise _PhaseFailed(word_failure(step.name, outcome.output))

    async def _read_inputs(self, base: str) -> dict[str, str]:
        """The habitat's inputs at ``base``, by path, their blob ids."""
        record = self._parts.detection.record
        dockerfile = None if record is None else record.dockerfile_path
        return await read_habitat_inputs(self._site.tree, base, dockerfile, self._parts.config)

    async def _run_phase[T](
        self, phase: HabitatPhase, span: Span, work: Callable[[], Awaitable[T]]
    ) -> T:
        """What ``work``, part of ``phase``, returns, its outcome recorded on ``span``, the
        last line it held back sent as it ends. Raises :class:`_PhaseFailed` naming the phase
        when the runtime or git fails, or for the step that fails."""
        try:
            done = await work()
        except (RuntimeFailed, TreeFailed) as error:
            span.set(**{_PHASE_OUTCOMES[phase]: "failed"})
            raise _PhaseFailed(word_phase_failure(phase, str(error))) from error
        except _PhaseFailed:
            span.set(**{_PHASE_OUTCOMES[phase]: "failed"})
            raise
        finally:
            await waited_out(self._lines.end())
        span.set(**{_PHASE_OUTCOMES[phase]: "passed"})
        return done

    async def _store_proof(self, start: ProofStart, failure: str | None) -> None:
        """Store the proof ``start`` began, ended now, failed with ``failure`` if any.
        Raises :class:`StoreFailed` when it can't be stored."""
        store = self._parts.store
        if store is not None:
            await store.save_habitat_proof(end_proof(start, self._parts.clock(), failure))

    async def _end(self, record: HabitatRecord) -> HabitatRecord:
        """``record``, saved and published as the build ends."""
        await self._parts.detection.change(record)
        return record

    def _make_sender(self, phase: HabitatPhase) -> Callable[[str], None]:
        """What sends each line of ``phase`` as progress."""
        return lambda line: self._lines.send(phase, line)

    def _make_labels(self) -> dict[str, str]:
        """The labels a build's images carry."""
        return {WORKSPACE_LABEL: self._parts.workspace_id}
