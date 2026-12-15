"""Running a verification step in a fresh container of its own, stopped once it ends, however it
ends: the habitat builder's proof steps, and, while habitats are on, every verification step
and agent's ``run_check``, from the slice digest their run uses, or refused while there's
none, on the workspace's run network, their traffic sent through the gateway's proxy, its
variables found once per run; a run that sets its checkout up from a digest, as a named set's
does, in a checkout made from the mirror for it."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import assert_never

from orbit.agent.application.cleanups import clean_up
from orbit.agent.application.fresh_checkouts import enter_fresh_checkout
from orbit.agent.application.held_images import HeldImages
from orbit.agent.application.ports import (
    Checkouts,
    ContainerPlace,
    HabitatRuntime,
    Place,
    RuntimeFailed,
    StepRunner,
)
from orbit.agent.domain.containers import UNNAMED_ORBIT, ContainerSpec, MountMode
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_MB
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
    container_id = (await runtime.start(container.spec)).container_id
    try:
        place = ContainerPlace(container_id, container.checkout)
        return await run_step(step, container.checkout, place)
    finally:
        await clean_up(runtime.stop(container_id))


async def find_no_env() -> Mapping[str, str]:
    """No variables, for containers no gateway's proxy serves."""
    return {}


@dataclass(frozen=True)
class ContainerSite:
    """Where the workspace ``workspace_id``'s verification steps run while habitats are on:
    in containers ``runtime`` starts, mounting its mirror at ``mirror`` beside their checkout,
    from the slice of the habitat whose ``record`` its detection holds now; a run that needs a
    checkout of its own has ``checkouts`` make it from that mirror, each run's digest is
    ``held`` while the run lasts, and each container has at most ``memory_mb`` MB of memory
    when set, is labelled as a run of the orbit ``orbit_id``, and gets the variables
    ``find_env`` gives as it starts, those sending its traffic through the gateway's proxy,
    none by default."""

    runtime: HabitatRuntime
    workspace_id: str
    mirror: str
    record: Callable[[], HabitatRecord | None]
    checkouts: Checkouts
    held: HeldImages = field(default_factory=HeldImages)
    memory_mb: int | None = DEFAULT_MEMORY_MB
    orbit_id: str = UNNAMED_ORBIT
    find_env: Callable[[], Awaitable[Mapping[str, str]]] = find_no_env


class RunEnv:
    """The variables a run's step containers get, as ``find_env`` gives them: found as its
    first step asks, and given to every later one, or the :class:`RuntimeFailed` that finding
    them raised raised again, so a run asks the gateway once however many steps it has."""

    def __init__(self, find_env: Callable[[], Awaitable[Mapping[str, str]]]) -> None:
        self._find_env = find_env
        self._finding = asyncio.Lock()
        self._found: Mapping[str, str] | RuntimeFailed | None = None

    async def find(self) -> Mapping[str, str]:
        """The run's variables, found on the first call. Raises :class:`RuntimeFailed` when
        they can't be found, on that call and every later one."""
        async with self._finding:
            if self._found is None:
                self._found = await _try_finding(self._find_env)
        if isinstance(self._found, RuntimeFailed):
            raise self._found
        return self._found


async def _try_finding(
    find_env: Callable[[], Awaitable[Mapping[str, str]]],
) -> Mapping[str, str] | RuntimeFailed:
    """The variables ``find_env`` gives, or the :class:`RuntimeFailed` it raises."""
    try:
        return await find_env()
    except RuntimeFailed as error:
        return error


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

    @property
    def memory_mb(self) -> int | None:
        """The memory limit, in MB, of each container steps start at the site; none on the
        host, or for no limit."""
        return None if self._site is None else self._site.memory_mb

    @property
    def held(self) -> frozenset[str]:
        """The digests runs hold at the site now; none on the host."""
        return frozenset() if self._site is None else self._site.held.held

    def hold_image(self, image: StepImage) -> AbstractContextManager[None]:
        """Hold ``image``'s digest, if it has one, at the site while the body runs, so no
        image removal takes it from the run between two of its steps; nothing for steps run on
        the host or refused."""
        if not isinstance(image, DigestSteps):
            return nullcontext()
        assert self._site is not None  # Only a site's images have digests.
        return self._site.held.hold(image.digest)

    def make_run_env(self) -> RunEnv:
        """The variables of one run's step containers, found once at the site as the run's
        first step starts; none on the host."""
        return RunEnv(find_no_env if self._site is None else self._site.find_env)

    def make_runner(
        self,
        run_step: StepRunner,
        image: StepImage,
        mode: MountMode = "overlay",
        env: RunEnv | None = None,
    ) -> StepRunner:
        """``run_step``, running each step as ``image`` says: in the place it's given on the
        host; each in a fresh container from its digest, mounting its checkout as ``mode``
        says, with the variables ``env`` finds, by default found once for this runner, a
        container that can't start or whose variables can't be found failing the step with the
        runtime's message; or failing every step with the refusal's message."""
        match image:
            case HostSteps():
                return run_step
            case StepsRefused(message=message):
                return _refuse_steps(message)
            case DigestSteps(digest=digest):
                assert self._site is not None  # Only a site's images have digests.
                run_env = self.make_run_env() if env is None else env
                return _run_from_digest(self._site, digest, mode, run_env, run_step)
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
        site = self._site
        return enter_fresh_checkout(site.checkouts, site.workspace_id, commit, name)


def _refuse_steps(message: str) -> StepRunner:
    """A runner failing every step with ``message``, running none."""

    async def refuse(step: VerificationStep, root: str, place: Place) -> StepOutcome:
        return StepFailed(message)

    return refuse


def _run_from_digest(
    site: ContainerSite, digest: str, mode: MountMode, env: RunEnv, run_step: StepRunner
) -> StepRunner:
    """``run_step``, running each step in a fresh container at ``site`` from ``digest``,
    mounting its checkout, the root it's given, as ``mode`` says, with the variables ``env``
    finds, once for the run; a container that can't start, or whose variables can't be found,
    fails the step with the runtime's message."""

    async def run(step: VerificationStep, root: str, place: Place) -> StepOutcome:
        mounts = ProofMounts(root, site.mirror, mode)
        try:
            step_run = StepRun(site.workspace_id, site.orbit_id, site.memory_mb, await env.find())
            spec = build_step_spec(step_run, digest, mounts)
            container = StepContainer(site.runtime, spec, root)
            return await run_step_in_container(container, step, run_step)
        except RuntimeFailed as error:
            return StepFailed(str(error))

    return run


HOST_IMAGES = StepImages()
"""Steps run on the host, as habitats are off."""
