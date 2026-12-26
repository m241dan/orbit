import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AbstractContextManager, nullcontext
from dataclasses import dataclass
from typing import assert_never

from orbit.agent.application.cleanups import enter_container
from orbit.agent.application.fresh_checkouts import enter_fresh_checkout
from orbit.agent.application.ports import (
    Checkouts,
    ContainerPlace,
    RunStep,
    RuntimeFailed,
    StepRunner,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import BindMount, ContainerSpec, MountMode, TestAccess
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.mounts import KEPT_TARGET, find_check_binds
from orbit.agent.domain.step_images import (
    DigestSteps,
    StepImage,
    StepsRefused,
    add_step_binds,
    build_step_spec,
    choose_step_image,
)
from orbit.agent.domain.verification import (
    CHANGED_SINCE_VARIABLE,
    StepFailed,
    StepOutcome,
    VerificationStep,
)
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal

NO_CHECKOUT = "/no-checkout"


@dataclass(frozen=True)
class StepContainer:
    site: RunSite
    spec: ContainerSpec
    checkout: str


async def run_step_in_container(
    container: StepContainer, step: VerificationStep, run_step: StepRunner
) -> StepOutcome:
    """How ``step`` came out, run by ``run_step`` in a fresh ``container`` stopped however it
    ends. Raises :class:`RuntimeFailed` when the container can't be started."""
    async with enter_container(container.site, container.spec) as container_id:
        place = ContainerPlace(container_id, container.checkout)
        return await run_step(step, container.checkout, place)


async def find_no_env() -> Mapping[str, str]:
    return {}


@dataclass(frozen=True)
class ContainerSite:
    run: RunSite
    workspace_id: str
    mirror: str
    record: Callable[[], HabitatRecord | None]
    checkouts: Checkouts
    find_env: Callable[[], Awaitable[Mapping[str, str]]] = find_no_env
    test_access: TestAccess = "none"
    tmp_size: Memory | None = None


class RunEnv:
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
    try:
        return await find_env()
    except RuntimeFailed as error:
        return error


class StepImages:
    def __init__(self, site: ContainerSite | None = None) -> None:
        self._site = site

    def choose_image(self) -> StepImage:
        if self._site is None:
            return StepsRefused(word_work_refusal(NOT_A_REPOSITORY))
        return choose_step_image(self._site.record())

    def choose_check_image(self, binds: Sequence[BindMount]) -> StepImage:
        """The image a run's checks use: the chosen one, with the contract and spec folders of
        the run's ``binds`` bound in."""
        return add_step_binds(self.choose_image(), find_check_binds(binds))

    @property
    def site(self) -> ContainerSite | None:
        return self._site

    @property
    def memory(self) -> Memory | None:
        return None if self._site is None else self._site.run.memory

    @property
    def held(self) -> frozenset[str]:
        return frozenset() if self._site is None else self._site.run.held.held

    def hold_image(self, image: StepImage) -> AbstractContextManager[None]:
        """Hold ``image``'s digest, if it has one, at the site while the body runs, so no image
        removal takes it between two of the run's steps."""
        if not isinstance(image, DigestSteps):
            return nullcontext()
        assert self._site is not None
        return self._site.run.held.hold(image.digest)

    def make_run_env(self) -> RunEnv:
        return RunEnv(find_no_env if self._site is None else self._site.find_env)

    def make_runner(
        self,
        run_step: StepRunner,
        image: StepImage,
        mode: MountMode = "overlay",
        env: RunEnv | None = None,
        changed_since: str | None = None,
    ) -> RunStep:
        """The runner of each step as ``image`` says, its containers given ``changed_since`` as
        :data:`CHANGED_SINCE_VARIABLE` when it's given; a container that can't start, or whose
        variables can't be found, fails the step with the runtime's message."""
        match image:
            case StepsRefused(message=message):
                return _refuse_steps(message)
            case DigestSteps():
                assert self._site is not None
                run_env = self.make_run_env() if env is None else env
                digest_run = DigestRun(self._site, image, mode, run_env, changed_since)
                return _run_from_digest(digest_run, run_step)
            case unexpected:
                assert_never(unexpected)

    async def add_kept_directory(self, image: StepImage, name: str) -> StepImage:
        """``image`` with the workspace's directory ``name``, whose files outlast the run, bound
        writable at ``KEPT_TARGET``; as it is for steps refused."""
        if not isinstance(image, DigestSteps):
            return image
        assert self._site is not None
        kept = await self._site.checkouts.keep_directory(self._site.workspace_id, name)
        return add_step_binds(image, (BindMount(kept, KEPT_TARGET, "writable"),))

    def make_checkout(
        self, image: StepImage, commit: str, name: str
    ) -> AbstractAsyncContextManager[str]:
        """The checkout ``name`` at ``commit``, made from the site's mirror and dropped on the
        way out; none for steps refused."""
        if not isinstance(image, DigestSteps):
            return nullcontext(NO_CHECKOUT)
        assert self._site is not None
        site = self._site
        return enter_fresh_checkout(site.checkouts, site.workspace_id, commit, name)


def _refuse_steps(message: str) -> RunStep:
    async def refuse(step: VerificationStep, root: str) -> StepOutcome:
        return StepFailed(message)

    return refuse


@dataclass(frozen=True)
class DigestRun:
    site: ContainerSite
    image: DigestSteps
    mode: MountMode
    env: RunEnv
    changed_since: str | None = None


def _add_changed_since(
    variables: Mapping[str, str], changed_since: str | None
) -> Mapping[str, str]:
    if changed_since is None:
        return variables
    return {**variables, CHANGED_SINCE_VARIABLE: changed_since}


def _run_from_digest(digest_run: DigestRun, run_step: StepRunner) -> RunStep:
    site, image = digest_run.site, digest_run.image

    async def run(step: VerificationStep, root: str) -> StepOutcome:
        mounts = ProofMounts(root, site.mirror, digest_run.mode)
        run_site = site.run
        try:
            found = await digest_run.env.find()
            variables = _add_changed_since(found, digest_run.changed_since)
            step_run = StepRun(
                site.workspace_id,
                run_site.orbit_id,
                run_site.memory,
                variables,
                site.test_access,
                site.tmp_size,
            )
            spec = build_step_spec(step_run, image.digest, mounts, image.binds)
            container = StepContainer(run_site, spec, root)
            return await run_step_in_container(container, step, run_step)
        except RuntimeFailed as error:
            return StepFailed(str(error))

    return run
