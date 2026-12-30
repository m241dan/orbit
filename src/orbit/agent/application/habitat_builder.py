import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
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
    ReadFailed,
    RuntimeFailed,
    SessionStore,
    SpecCopies,
    StepRunner,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.run_mounts import NO_SPEC_COPY_FILES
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
    choose_tmp_size,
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
from orbit.agent.domain.memory import choose_work_rank
from orbit.agent.domain.run_images import choose_kept_images
from orbit.agent.domain.verification import StepPassed, VerificationStep
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import stop, waited_out
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import Event, HabitatPhase, HabitatProgress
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

ASKED: Final = "asked by the owner"

PROPOSED: Final = "proposed by the builder"

_PHASE_OUTCOMES: dict[HabitatPhase, str] = {
    "build": AttributeKey.HABITAT_BUILD_OUTCOME,
    "slice": AttributeKey.HABITAT_SLICE_OUTCOME,
    "prove": AttributeKey.HABITAT_PROOF_OUTCOME,
}


@dataclass(frozen=True)
class HabitatCheckouts:
    """The workspace's shared ``checkouts`` made from its ``mirror``, and the ``spec_copies``
    that write the spec folders its hidden variants run over."""

    checkouts: Checkouts
    mirror: str
    spec_copies: SpecCopies = NO_SPEC_COPY_FILES


@dataclass(frozen=True)
class BuilderSite:
    run: RunSite
    tools_image: str
    checkouts: NumberedCheckouts
    mirror: str
    tree: CoderTree
    run_step: StepRunner
    seat: CheckSeat
    find_env: Callable[[], Awaitable[Mapping[str, str]]] = find_no_env


async def find_no_recipe_digests() -> frozenset[str]:
    return frozenset()


@dataclass(frozen=True)
class BuilderParts:
    workspace_id: str
    site: BuilderSite
    detection: HabitatDetection
    config: HabitatConfig | None
    task_checks: Callable[[], Sequence[VerificationStep]]
    store: SessionStore
    post: Callable[[Event], None]
    clock: Callable[[], datetime]
    telemetry: Telemetry = field(default_factory=NoTelemetry)
    sleep: Sleep = sleep_for
    bootstrap_slices: Callable[[], Collection[str]] = frozenset
    recipe_digests: Callable[[], Awaitable[Collection[str]]] = find_no_recipe_digests


@dataclass(frozen=True)
class _Images:
    habitat: str
    slice: str


@dataclass(frozen=True)
class ProposedBuild:
    checkout: str
    base: str
    record: HabitatRecord


@dataclass(frozen=True)
class BuildFailed:
    failure: str


class _PhaseFailed(Exception):
    def __init__(self, failure: str) -> None:
        super().__init__(failure)
        self.failure = failure


class _ProgressLines:
    def __init__(self, parts: BuilderParts) -> None:
        self._workspace_id = parts.workspace_id
        self._post = parts.post
        self._clock = parts.clock
        self._sleep = parts.sleep
        self._throttle = ProgressThrottle()
        self._timer: asyncio.Task[None] | None = None

    def send(self, phase: HabitatPhase, line: str) -> None:
        progress = HabitatProgress(workspace_id=self._workspace_id, phase=phase, line=line)
        self._take(pass_line(self._throttle, progress, self._clock()))
        if self._throttle.held is not None and (self._timer is None or self._timer.done()):
            self._timer = asyncio.create_task(self._flush_when_due())

    async def end(self) -> None:
        await self.stop()
        self._take(end_phase(self._throttle))

    async def stop(self) -> None:
        if self._timer is not None:
            await stop(self._timer)
            self._timer = None

    async def _flush_when_due(self) -> None:
        while (due := find_flush_time(self._throttle)) is not None:
            await self._sleep(max(due - self._clock(), timedelta()))
            self._take(flush_held(self._throttle, self._clock()))

    def _take(self, throttled: Throttled) -> None:
        self._throttle = throttled.throttle
        if throttled.sent is not None:
            self._post(throttled.sent)


class HabitatBuilder:
    """Builds, slices and proves the workspace's habitat, one build at a time and at most one
    more queued behind it, running them in the background and posting a crash with
    ``parts.post``."""

    def __init__(self, parts: BuilderParts) -> None:
        self._parts = parts
        self._site = parts.site
        self._lines = _ProgressLines(parts)
        self._queued_reason: str | None = None
        self._running = Background("habitat build", self._publish)
        self._turn = asyncio.Lock()
        self.on_broken: Callable[[HabitatRecord], Awaitable[None]] = ignore_awaited

    @property
    def activity(self) -> BuildActivity:
        """Whether a build runs now, in the background or of a proposal, counting one started in
        the background before its task first runs."""
        return "building" if self._running.running or self._turn.locked() else "idle"

    def start(self, reason: str) -> None:
        """Start a build for ``reason`` in the background, or, while one runs, queue it in place
        of any queued already; nothing once closed."""
        if self.activity == "building":
            self._queued_reason = reason
            return
        self._running.start(self._run(reason))

    async def open(self) -> None:
        detection = self._parts.detection
        await detection.detect()
        record = detection.record
        if record is not None and is_built_on_open(record):
            self.start(OPENED)

    async def close(self) -> None:
        """Stop the build running in the background, if any, and start none from now on."""
        await self._running.close()

    async def _publish(self, event: Event) -> None:
        self._parts.post(event)

    async def _run(self, reason: str) -> None:
        async with self._turn:
            record = self._parts.detection.record
            assert record is not None
            ended = await self._build_once(record, reason)
        if ended.state == "broken":
            await self.on_broken(ended)
        queued = self._queued_reason
        if queued is not None:
            self._queued_reason = None
            await self._run(queued)

    async def _build_once(self, record: HabitatRecord, reason: str) -> HabitatRecord:
        try:
            return await self._build_traced(record, reason)
        finally:
            await waited_out(self._lines.stop())

    async def build_proposal(self, proposed: ProposedBuild) -> ProvenBuild | BuildFailed:
        """The build of ``proposed``'s checkout, sliced and proven, or why it failed, once the
        running build has ended; the habitat's record is published building and proving
        meanwhile, unsaved, then put back. Raises :class:`StoreFailed` when its proof can't be
        stored."""
        try:
            async with self._turn:
                return await self._build_proposal_traced(proposed)
        finally:
            await waited_out(self._lines.stop())
            self._start_queued()

    def _start_queued(self) -> None:
        queued = self._queued_reason
        if queued is not None and not self._running.running:
            self._queued_reason = None
            self._running.start(self._run(queued))

    async def _build_proposal_traced(self, proposed: ProposedBuild) -> ProvenBuild | BuildFailed:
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
        attributes = {
            AttributeKey.WORKSPACE_ID: self._parts.workspace_id,
            AttributeKey.HABITAT_BUILD_REASON: reason,
        }
        with no_span(), self._parts.telemetry.span(SpanName.HABITAT_BUILD, attributes) as span:
            ended = await self._build_saved(record, span)
            await self._remove_superseded()
            return ended

    async def _build_saved(self, record: HabitatRecord, span: Span) -> HabitatRecord:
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
        unless a build runs, whose end removes them; a failure is recorded on the span current."""
        if self._turn.locked():
            return
        async with self._turn:
            await self._remove_superseded()

    async def _remove_superseded(self) -> None:
        parts = self._parts
        try:
            recipes = await parts.recipe_digests()
        except ReadFailed as error:
            current_span().event(
                SpanEventName.HABITAT_CLEANUP_FAILED, {AttributeKey.ERROR_MESSAGE: str(error)}
            )
            return
        record = parts.detection.record
        held = self._site.run.held.held
        keep = choose_kept_images(record, parts.bootstrap_slices(), held, recipes)
        await clean_up(self._remove_images(keep))

    async def _remove_images(self, keep: frozenset[str]) -> None:
        await self._site.run.runtime.remove_images(self._parts.workspace_id, keep)

    async def _break_unsaved(self, record: HabitatRecord, failure: str) -> HabitatRecord:
        detection = self._parts.detection
        broken = break_habitat(detection.record or record, failure)
        await detection.show(broken)
        return broken

    async def _build(self, record: HabitatRecord, span: Span) -> HabitatRecord:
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
        return await self._make_images_with(partial(self._build_image, record, base), span)

    async def _make_images_with(self, build: Callable[[], Awaitable[str]], span: Span) -> _Images:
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
        assert record.dockerfile_path is not None
        async with self._site.checkouts.enter(base, "build") as checkout:
            return await self._build_in(checkout, record)

    async def _build_in(self, checkout: str, record: HabitatRecord) -> str:
        assert record.dockerfile_path is not None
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
        try:
            build = await self._prove_stored(images, base, record.verify, span)
        except _PhaseFailed as failed:
            return break_habitat(record, failed.failure)
        return prove(record, build, self._parts.clock())

    async def _prove_stored(
        self, images: _Images, base: str, verify: tuple[VerificationStep, ...], span: Span
    ) -> ProvenBuild:
        start = ProofStart(images.slice, base, self._parts.clock())
        try:
            build = await self._run_phase("prove", span, lambda: self._prove(images, base, verify))
        except _PhaseFailed as failed:
            await self._store_proof(start, failed.failure)
            raise
        return replace(build, proof_id=await self._store_proof(start, None))

    async def _prove(
        self, images: _Images, base: str, verify: tuple[VerificationStep, ...]
    ) -> ProvenBuild:
        setup = self._site.tree.setup
        proof = choose_proof_steps(setup, self._parts.task_checks(), verify)
        if isinstance(proof, NoProofSteps):
            raise _PhaseFailed(proof.message)
        async with self._site.seat.hold(choose_work_rank("habitat_proof")):
            await self._run_proof(images.slice, base, proof, choose_checkout_modes(proof, setup))
        inputs = await self._read_inputs(base)
        return ProvenBuild(images.habitat, images.slice, base, inputs, verify)

    async def _run_proof(
        self, image: str, base: str, proof: ProofSteps, modes: tuple[MountMode, ...]
    ) -> None:
        site = self._site
        variables = await site.find_env()
        config = self._parts.config
        run = StepRun(
            self._parts.workspace_id,
            site.run.orbit_id,
            site.run.memory.pod,
            variables,
            choose_test_access(config),
            choose_tmp_size(config),
        )
        async with site.checkouts.enter(base, "proof") as checkout:
            for step, mode in zip(proof.steps, modes, strict=True):
                mounts = ProofMounts(checkout, site.mirror, mode)
                await self._run_proof_step(run, image, step, mounts)

    async def _run_proof_step(
        self, run: StepRun, image: str, step: VerificationStep, mounts: ProofMounts
    ) -> None:
        self._lines.send("prove", f"Running {step.name}")
        site = self._site
        spec = build_proof_spec(run, image, mounts)
        container = StepContainer(site.run, spec, mounts.checkout)
        outcome = await run_step_in_container(container, step, site.run_step)
        for line in outcome.output.splitlines():
            self._lines.send("prove", line)
        if not isinstance(outcome, StepPassed):
            raise _PhaseFailed(word_failure(step.name, outcome.output))

    async def _read_inputs(self, base: str) -> dict[str, str]:
        record = self._parts.detection.record
        dockerfile = None if record is None else record.dockerfile_path
        return await read_habitat_inputs(self._site.tree, base, dockerfile, self._parts.config)

    async def _run_phase[T](
        self, phase: HabitatPhase, span: Span, work: Callable[[], Awaitable[T]]
    ) -> T:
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

    async def _store_proof(self, start: ProofStart, failure: str | None) -> int:
        proof = end_proof(start, self._parts.clock(), failure)
        return await self._parts.store.save_habitat_proof(proof)

    async def _end(self, record: HabitatRecord) -> HabitatRecord:
        await self._parts.detection.change(record)
        return record

    def _make_sender(self, phase: HabitatPhase) -> Callable[[str], None]:
        return lambda line: self._lines.send(phase, line)

    def _make_labels(self) -> dict[str, str]:
        return {WORKSPACE_LABEL: self._parts.workspace_id}
