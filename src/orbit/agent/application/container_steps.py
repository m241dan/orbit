"""Running a verification step in a fresh container of its own, stopped once it ends, however it
ends: the habitat builder's proof steps, and, while habitats are on, every verification step
and agent's ``run_check``, from the slice digest their run uses, or refused while there's
none; a run that sets its checkout up from a digest, as a named set's does, in a checkout made
from the mirror for it."""

from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any, assert_never

from orbit.agent.application.ports import (
    Checkouts,
    ContainerPlace,
    HabitatRuntime,
    Place,
    RuntimeFailed,
    StepRunner,
    TreeFailed,
)
from orbit.agent.domain.containers import ContainerSpec, MountMode
from orbit.agent.domain.habitat_proofs import ProofMounts
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.step_images import (
    DigestSteps,
    HostSteps,
    StepImage,
    StepsRefused,
    build_step_spec,
    choose_step_image,
)
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.execution.cancelling import waited_out
from orbit.tracing import SpanEventName, current_span


async def clean_up(work: Coroutine[Any, Any, None]) -> None:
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


@dataclass(frozen=True)
class StepContainer:
    """A container to run a step in: started through ``runtime`` as ``spec`` says, the step
    run in its ``checkout``, as the container sees it."""

    runtime: HabitatRuntime
    spec: ContainerSpec
    checkout: str


async def run_step_in_container(
    container: StepContainer, step: VerificationStep, run_step: StepRunner
) -> StepOutcome:
    """How ``step`` came out, run by ``run_step`` in a fresh ``container``, stopped once it
    ends. Raises :class:`RuntimeFailed` when the container can't be started."""
    runtime = container.runtime
    container_id = await runtime.start(container.spec)
    try:
        place = ContainerPlace(container_id, container.checkout)
        return await run_step(step, container.checkout, place)
    finally:
        await clean_up(runtime.stop(container_id))


@dataclass(frozen=True)
class ContainerSite:
    """Where the workspace ``workspace_id``'s verification steps run while habitats are on:
    in containers ``runtime`` starts, mounting its mirror at ``mirror`` beside their checkout,
    from the slice of the habitat whose ``record`` its detection holds now; a run that needs a
    checkout of its own has ``checkouts`` make it from that mirror."""

    runtime: HabitatRuntime
    workspace_id: str
    mirror: str
    record: Callable[[], HabitatRecord | None]
    checkouts: Checkouts


class StepImages:
    """Says where verification steps run now, and runs them there: on the host without a
    ``site``, as habitats are off; else in containers at ``site`` from the slice digest its
    habitat was last proven on, refused while it was never proven."""

    def __init__(self, site: ContainerSite | None = None) -> None:
        self._site = site

    def choose_image(self) -> StepImage:
        """Where steps run now, as the habitat stands."""
        if self._site is None:
            return HostSteps()
        return choose_step_image(self._site.record())

    def make_runner(
        self, run_step: StepRunner, image: StepImage, mode: MountMode = "overlay"
    ) -> StepRunner:
        """``run_step``, running each step as ``image`` says: in the place it's given on the
        host; each in a fresh container from its digest, mounting its checkout as ``mode``
        says, a container that can't start failing the step with the runtime's message; or
        failing every step with the refusal's message."""
        match image:
            case HostSteps():
                return run_step
            case StepsRefused(message=message):
                return _refuse_steps(message)
            case DigestSteps(digest=digest):
                assert self._site is not None  # Only a site's images have digests.
                return _run_from_digest(self._site, digest, mode, run_step)
            case unexpected:
                assert_never(unexpected)

    def make_checkout(
        self, image: StepImage, commit: str, name: str
    ) -> AbstractAsyncContextManager[str] | None:
        """The checkout ``name`` at ``commit``, made from the site's mirror and dropped on the
        way out, for steps run from ``image``'s digest, as a container reaches no other
        repository's git; ``None`` for steps run on the host or refused."""
        if not isinstance(image, DigestSteps):
            return None
        assert self._site is not None  # Only a site's images have digests.
        return _enter_checkout(self._site, commit, name)


@asynccontextmanager
async def _enter_checkout(site: ContainerSite, commit: str, name: str) -> AsyncIterator[str]:
    """The path of the checkout ``name`` at ``commit``, made from ``site``'s mirror, one left by
    an earlier orbit under its name dropped first, and dropped on the way out, however the body
    ends, cancellation included, a failure to drop it recorded on the current span."""
    checkouts = site.checkouts
    left = await checkouts.find(site.workspace_id, name)
    if left is not None:
        await checkouts.drop(left)
    path = await checkouts.make(site.workspace_id, commit, name)
    try:
        yield path
    finally:
        await clean_up(checkouts.drop(path))


def _refuse_steps(message: str) -> StepRunner:
    """A runner failing every step with ``message``, running none."""

    async def refuse(step: VerificationStep, root: str, place: Place) -> StepOutcome:
        return StepFailed(message)

    return refuse


def _run_from_digest(
    site: ContainerSite, digest: str, mode: MountMode, run_step: StepRunner
) -> StepRunner:
    """``run_step``, running each step in a fresh container at ``site`` from ``digest``,
    mounting its checkout, the root it's given, as ``mode`` says; a container that can't start
    fails the step with the runtime's message."""

    async def run(step: VerificationStep, root: str, place: Place) -> StepOutcome:
        mounts = ProofMounts(root, site.mirror, mode)
        spec = build_step_spec(site.workspace_id, digest, mounts)
        try:
            container = StepContainer(site.runtime, spec, root)
            return await run_step_in_container(container, step, run_step)
        except RuntimeFailed as error:
            return StepFailed(str(error))

    return run


HOST_IMAGES = StepImages()
"""Steps run on the host, as habitats are off."""
