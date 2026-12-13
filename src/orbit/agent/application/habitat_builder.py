"""Building a workspace's habitat: its image built from a checkout at the base commit, the
agent slice added onto it, and the result proven by running ``[setup]`` and the task checks in
fresh containers of the slice, holding a check slot, then the proof stored and the record
proven or broken, saved and published.

One build runs at a time per workspace, in the background with no span current, and at most
one more waits in its queue, run once the running one ends; the builder is the single owner of
whether a build runs, starting one or queuing it behind the running one, newest reason winning.
Every container and checkout a build makes is gone when it ends, however it ends, cancellation
and closing included.
"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.habitat_detection import HabitatDetection, read_habitat_inputs
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    ContainerPlace,
    HabitatRuntime,
    RuntimeFailed,
    SessionStore,
    StepRunner,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.domain.build_progress import (
    ProgressThrottle,
    Throttled,
    end_phase,
    find_flush_time,
    flush_held,
    pass_line,
)
from orbit.agent.domain.containers import WORKSPACE_LABEL, BuildSpec, MountMode
from orbit.agent.domain.habitat_proofs import (
    NoProofSteps,
    ProofMounts,
    ProofStart,
    ProofSteps,
    build_proof_spec,
    choose_checkout_modes,
    choose_proof_steps,
    end_proof,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import (
    BuildActivity,
    BuildBlocked,
    HabitatRecord,
    ProvenBuild,
    break_habitat,
    check_build,
    is_built_on_open,
    prove,
    start_building,
    start_proving,
    word_failure,
    word_phase_failure,
    word_save_failure,
)
from orbit.agent.domain.verification import StepPassed, VerificationStep
from orbit.execution.cancelling import stop, waited_out
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import Event, HabitatPhase, HabitatProgress
from orbit.protocol.habitats import HabitatRefusal, word_habitat_refusal
from orbit.tracing import (
    AttributeKey,
    NoTelemetry,
    Span,
    SpanEventName,
    SpanName,
    Telemetry,
    current_span,
    no_span,
)

OPENED: Final = "opened"
"""The reason for a build started as its workspace opens."""

ASKED: Final = "asked by the owner"
"""The reason for a build the owner asked for, with ``BuildHabitat``."""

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
    """Where a habitat is built and proven: through ``runtime``, its slice from
    ``tools_image``, in checkouts ``checkouts`` makes from the workspace's mirror at
    ``mirror``, reading the base commit and the inputs from ``tree``, each proof step run by
    ``run_step``, holding a check slot at ``seat``."""

    runtime: HabitatRuntime
    tools_image: str
    checkouts: Checkouts
    mirror: str
    tree: CoderTree
    run_step: StepRunner
    seat: CheckSeat


@dataclass(frozen=True)
class BuilderParts:
    """What a builder uses: the ``workspace_id`` it builds for, the ``site`` it builds at,
    the ``detection`` owning the record, the project's ``[habitat]`` table, ``config``, the
    ``task_checks`` that prove it now, the ``store`` its proofs are kept in, if any, what
    ``post``\\s its progress, the ``clock`` its progress is throttled by, the
    ``telemetry`` each build is traced with, and what ``sleep``\\s until a line held back is
    due."""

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


@dataclass(frozen=True)
class BuildRefused:
    """A build that didn't start, and why: its ``message``."""

    message: str


@dataclass(frozen=True)
class BuildEnded:
    """A build that ran, leaving the habitat's ``record``, proven or broken, broken unsaved
    when its store failed."""

    record: HabitatRecord


BuildOutcome = BuildEnded | BuildRefused
"""How asking for a build came out."""


@dataclass(frozen=True)
class _Images:
    """The ``habitat`` image a build made and the ``slice`` added onto it, by their ids."""

    habitat: str
    slice: str


class _PhaseFailed(Exception):
    """A phase of the build failed: ``failure`` says which, and why."""

    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


async def _clean_up(work: Coroutine[Any, Any, None]) -> None:
    """Await ``work``, a cleanup, to its end, however often this is cancelled meanwhile, a
    runtime or git failure of it recorded on the span current rather than raised, so the
    outcome of the work it cleans up after stands."""
    await waited_out(_note_failure(work))


async def _note_failure(work: Coroutine[Any, Any, None]) -> None:
    """Await ``work``, recording a runtime or git failure of it on the span current."""
    try:
        await work
    except (RuntimeFailed, TreeFailed) as error:
        current_span().event(SpanEventName.HABITAT_CLEANUP_FAILED, {"error": str(error)})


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
        self._activity: BuildActivity = "idle"
        self._checkouts_made = 0
        self._lines = _ProgressLines(parts)
        self._queued: str | None = None  # Why the build queued behind the running one is run.
        self._running = Background("habitat build", self._publish)

    @property
    def activity(self) -> BuildActivity:
        """Whether a build runs now, or one was just started in the background: it starts
        building once its task first runs."""
        return "building" if self._running.running else self._activity

    def start(self, reason: str) -> None:
        """Start a build for ``reason`` in the background, or, while one runs, queue it to run
        once that one ends, in place of any queued already, so the newest is built. Nothing
        once closed."""
        if self.activity == "building":
            self._queued = reason
            return
        self._running.start(self.build(reason))

    def ask(self) -> HabitatRefusal | None:
        """Start a build the owner asked for in the background; why it's refused instead, while
        one runs or without a Dockerfile, if it is."""
        checked = check_build(self._parts.detection.record, self.activity)
        if isinstance(checked, BuildBlocked):
            return checked.reason
        self.start(ASKED)
        return None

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

    async def build(self, reason: str) -> BuildOutcome:
        """Build, slice and prove the habitat, for ``reason``, in a span of its own, saving and
        publishing the record as it goes, then the build queued meanwhile, if any, as
        :meth:`start` says; refused while a build runs, or without a Dockerfile. A store that
        fails ends the build, the failure recorded on the span and the record broken by it
        published unsaved."""
        record = check_build(self._parts.detection.record, self._activity)
        if isinstance(record, BuildBlocked):
            return BuildRefused(word_habitat_refusal(record.reason))
        self._activity = "building"
        try:
            return BuildEnded(await self._build_queued(record, reason))
        finally:
            self._activity = "idle"

    async def _build_queued(self, record: HabitatRecord, reason: str) -> HabitatRecord:
        """The record ``record`` comes to built for ``reason``, then for each build queued
        while it ran."""
        ended = await self._build_once(record, reason)
        queued = self._queued
        if queued is None:
            return ended
        self._queued = None
        return await self._build_queued(self._parts.detection.record or ended, queued)

    async def _build_once(self, record: HabitatRecord, reason: str) -> HabitatRecord:
        """The record ``record`` comes to built for ``reason``, no line timer left running."""
        try:
            return await self._build_traced(record, reason)
        finally:
            await waited_out(self._lines.stop())

    async def _build_traced(self, record: HabitatRecord, reason: str) -> HabitatRecord:
        """The record ``record`` comes to, built for ``reason`` in a span of its own."""
        attributes = {
            AttributeKey.WORKSPACE_ID: self._parts.workspace_id,
            AttributeKey.HABITAT_BUILD_REASON: reason,
        }
        with no_span(), self._parts.telemetry.span(SpanName.HABITAT_BUILD, attributes) as span:
            try:
                ended = await self._build(record, span)
            except StoreFailed as exc:
                failure = word_save_failure(str(exc))
                span.error(failure, exc)
                return await self._break_unsaved(record, failure)
            span.set(**{AttributeKey.HABITAT_STATE: ended.state})
            return ended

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
        habitat = await self._run_phase("build", span, lambda: self._build_image(record, base))
        site = self._site
        labels = self._make_labels()
        sliced = await self._run_phase(
            "slice",
            span,
            lambda: site.runtime.add_slice(
                habitat, site.tools_image, labels, self._make_sender("slice")
            ),
        )
        return _Images(habitat, sliced)

    async def _build_image(self, record: HabitatRecord, base: str) -> str:
        """The id of the image built from ``record``'s Dockerfile in a checkout at ``base``,
        dropped once the build ends."""
        assert record.dockerfile_path is not None  # Only a habitat with one is built.
        checkout = await self._make_checkout(base, "build")
        try:
            spec = BuildSpec(checkout, record.dockerfile_path, record.target, self._make_labels())
            return await self._site.runtime.build(spec, self._make_sender("build"))
        finally:
            await _clean_up(self._site.checkouts.drop(checkout))

    async def _prove_images(
        self, record: HabitatRecord, images: _Images, base: str, span: Span
    ) -> HabitatRecord:
        """``record`` proven on ``images``, built at ``base``, or broken by the step that
        failed, its proof stored either way. Raises :class:`StoreFailed` when the proof can't
        be stored."""
        start = ProofStart(images.slice, base, self._parts.clock())
        try:
            build = await self._run_phase("prove", span, lambda: self._prove(images, base))
        except _PhaseFailed as failed:
            await self._store_proof(start, failed.failure)
            return break_habitat(record, failed.failure)
        await self._store_proof(start, None)
        return prove(record, build, self._parts.clock())

    async def _prove(self, images: _Images, base: str) -> ProvenBuild:
        """The build of ``images`` at ``base``, proven by the steps that prove it now, each
        run in a fresh container, holding a check slot. Raises :class:`_PhaseFailed` when there
        are none, or for the first that fails."""
        setup = self._site.tree.setup
        proof = choose_proof_steps(setup, self._parts.task_checks())
        if isinstance(proof, NoProofSteps):
            raise _PhaseFailed(proof.message)
        async with self._site.seat.hold():
            await self._run_proof(images.slice, base, proof, choose_checkout_modes(proof, setup))
        inputs = await self._read_inputs(base)
        return ProvenBuild(images.habitat, images.slice, base, inputs, proof.steps)

    async def _run_proof(
        self, image: str, base: str, proof: ProofSteps, modes: tuple[MountMode, ...]
    ) -> None:
        """Run ``proof``'s steps in order, each in a container of the slice ``image`` mounting
        a checkout at ``base`` as ``modes`` say, dropped once they end. Raises
        :class:`_PhaseFailed` for the first that fails."""
        checkout = await self._make_checkout(base, "proof")
        try:
            for step, mode in zip(proof.steps, modes, strict=True):
                mounts = ProofMounts(checkout, self._site.mirror, mode)
                await self._run_proof_step(image, step, mounts)
        finally:
            await _clean_up(self._site.checkouts.drop(checkout))

    async def _run_proof_step(
        self, image: str, step: VerificationStep, mounts: ProofMounts
    ) -> None:
        """Run ``step`` in a fresh container of ``image`` with ``mounts``, stopped once it
        ends, sending its output as progress. Raises :class:`_PhaseFailed` when it fails."""
        runtime = self._site.runtime
        self._lines.send("prove", f"Running {step.name}")
        spec = build_proof_spec(self._parts.workspace_id, image, mounts)
        container = await runtime.start(spec)
        try:
            place = ContainerPlace(container, mounts.checkout)
            outcome = await self._site.run_step(step, mounts.checkout, place)
        finally:
            await _clean_up(runtime.stop(container))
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

    async def _make_checkout(self, base: str, kind: str) -> str:
        """A fresh checkout at ``base``, named for ``kind`` and numbered, one left by an
        earlier orbit under its name dropped first."""
        checkouts = self._site.checkouts
        workspace_id = self._parts.workspace_id
        self._checkouts_made += 1
        name = f"{kind}-{self._checkouts_made}"
        left = await checkouts.find(workspace_id, name)
        if left is not None:
            await checkouts.drop(left)
        return await checkouts.make(workspace_id, base, name)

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
