import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    asynccontextmanager,
    nullcontext,
)
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import assert_never

from orbit.agent.application.cleanups import clean_up, enter_container
from orbit.agent.application.container_cpu import measure_step_cpu
from orbit.agent.application.fresh_checkouts import enter_fresh_checkout
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.ports import (
    Checkouts,
    ContainerPlace,
    RunStep,
    RuntimeFailed,
    SpecCopies,
    SpecCopyFailed,
    StepRunner,
    TreeFailed,
)
from orbit.agent.application.recipe_images import WorkRecipes
from orbit.agent.application.run_mounts import NO_SPEC_COPY_FILES
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.containers import BindMount, ContainerSpec, MountMode, TestAccess
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.mounts import KEPT_TARGET, find_check_binds
from orbit.agent.domain.proofs import HiddenVariant, hide_variant_outcome, word_hidden_unprepared
from orbit.agent.domain.step_images import (
    DigestSteps,
    PodAccess,
    StepImage,
    StepsRefused,
    add_step_binds,
    build_hidden_image,
    build_image_spec,
    build_variant_image,
    choose_step_image,
    find_variant_source,
    strip_command_access,
)
from orbit.agent.domain.verification import (
    CHANGED_SINCE_VARIABLE,
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal

NO_CHECKOUT = "/no-checkout"

HIDDEN_VARIANT = "hidden-variant"

HIDDEN_SET = "hidden-set"

VariantSteps = Mapping[str, HiddenVariant]


@dataclass(frozen=True)
class AddedVariables:
    """The variables a runner's unsealed containers get beside the run's: ``changed_since`` as
    :data:`CHANGED_SINCE_VARIABLE` when it's given, and ``others``; a sealed container gets its
    image's own variables alone."""

    changed_since: str | None = None
    others: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


NO_ADDED_VARIABLES = AddedVariables()


@dataclass(frozen=True)
class StepContainer:
    site: RunSite
    spec: ContainerSpec
    checkout: str


async def run_step_in_container(
    container: StepContainer, step: VerificationStep, run_step: StepRunner
) -> StepOutcome:
    """How ``step`` came out, run by ``run_step`` in a fresh ``container`` stopped however it
    ends, the CPU time it used noted as :func:`measure_step_cpu` notes it. Raises
    :class:`RuntimeFailed` when the container can't be started."""
    async with enter_container(container.site, container.spec) as container_id:
        place = ContainerPlace(container_id, container.checkout)
        async with measure_step_cpu(container.site.runtime, container_id):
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
    spec_copies: SpecCopies = NO_SPEC_COPY_FILES
    recipes: WorkRecipes | None = None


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


MakeRunner = Callable[[StepImage, MountMode, RunEnv], RunStep]


@dataclass(frozen=True)
class SetUpCheckout:
    """The fresh checkout ``name`` at ``commit`` a set runs in, from ``image`` with the
    workspace's directory ``kept`` bound in when it's named, after ``setup`` when there is one."""

    image: StepImage
    commit: str
    name: str
    kept: str | None
    setup: Setup | None


@dataclass(frozen=True)
class CheckoutSteps:
    root: str
    image: StepImage
    env: RunEnv
    make: MakeRunner

    def make_runner(self, image: StepImage) -> RunStep:
        return self.make(image, "overlay", self.env)


@dataclass(frozen=True)
class SetupUnpassed:
    step: VerificationStep
    outcome: StepFailed | StepKilled


def enter_nothing(root: str) -> AbstractAsyncContextManager[None]:
    return nullcontext()


@dataclass(frozen=True)
class SetUpWork[R]:
    """What runs in a set-up checkout: ``make_runner`` builds each runner from an image, a mount
    mode and the run's variables; ``run_steps`` runs the steps once the setup passed; ``enter``
    wraps the setup and the steps, given the checkout's root."""

    make_runner: MakeRunner
    run_steps: Callable[[CheckoutSteps], Awaitable[R]]
    enter: Callable[[str], AbstractAsyncContextManager[None]] = enter_nothing


async def _run_setup(steps: CheckoutSteps, setup: Setup | None) -> SetupUnpassed | None:
    if setup is None:
        return None
    step = setup_step(setup)
    outcome = await steps.make(steps.image, "writable", steps.env)(step, steps.root)
    return None if isinstance(outcome, StepPassed) else SetupUnpassed(step, outcome)


class StepImages:
    def __init__(self, site: ContainerSite | None = None) -> None:
        self._site = site
        self._names = None if site is None else NumberedCheckouts(site.checkouts, site.workspace_id)

    def choose_image(self) -> StepImage:
        if self._site is None:
            return StepsRefused(word_work_refusal(NOT_A_REPOSITORY))
        return choose_step_image(self._site.record())

    def choose_check_image(self, binds: Sequence[BindMount]) -> StepImage:
        """The image a run's checks use: the chosen one, with the contract and spec folders of
        the run's ``binds`` bound in."""
        return add_step_binds(self.choose_image(), find_check_binds(binds))

    async def choose_work_image(self, root: str) -> StepImage:
        """The image the work in the checkout at ``root`` runs on: the one proven for its own
        recipe, where the site reads recipes, as in a workspace whose commands run in Forge
        pods; else the chosen one."""
        site = self._site
        if site is None or site.recipes is None:
            return self.choose_image()
        return await site.recipes.choose(root, site.record())

    async def choose_work_check_image(self, root: str, binds: Sequence[BindMount]) -> StepImage:
        """The image the checks of the work at ``root`` use: :meth:`choose_work_image`'s, with
        the contract and spec folders of the run's ``binds`` bound in."""
        return add_step_binds(await self.choose_work_image(root), find_check_binds(binds))

    def make_command_images(self) -> StepImages:
        """The step images an agent's commands run from: the site's, without the test Podman or
        an in-memory /tmp."""
        if self._site is None:
            return self
        access = strip_command_access(PodAccess(self._site.test_access, self._site.tmp_size))
        return StepImages(
            replace(self._site, test_access=access.test_access, tmp_size=access.tmp_size)
        )

    @property
    def site(self) -> ContainerSite | None:
        return self._site

    @property
    def memory(self) -> Memory | None:
        return None if self._site is None else self._site.run.memory.pod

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
        added: AddedVariables = NO_ADDED_VARIABLES,
    ) -> RunStep:
        """The runner of each step as ``image`` says, its containers given the ``added``
        variables as :class:`AddedVariables` says; a container that can't start, or whose
        variables can't be found, fails the step with the runtime's message."""
        match image:
            case StepsRefused(message=message):
                return _refuse_steps(message)
            case DigestSteps():
                assert self._site is not None
                run_env = self.make_run_env() if env is None else env
                digest_run = DigestRun(self._site, image, mode, run_env, added)
                return _run_from_digest(digest_run, run_step)
            case unexpected:
                assert_never(unexpected)

    def add_variants(
        self, shared: RunStep, run_step: StepRunner, image: StepImage, variants: VariantSteps
    ) -> RunStep:
        """``shared``, but for the steps ``variants`` names, each run by ``run_step`` from
        ``image`` sealed with its hidden variant, as :meth:`make_variant_runner` runs it, and
        coming out with nothing of the variant's output, as :func:`hide_variant_outcome` says;
        a variant Orbit couldn't lay out fails its step unstarted."""

        async def run(step: VerificationStep, root: str) -> StepOutcome:
            variant = variants.get(step.name)
            if variant is None:
                return await shared(step, root)
            try:
                outcome = await self.make_variant_runner(run_step, image, variant)(step, root)
            except SpecCopyFailed, TreeFailed:
                return StepFailed(word_hidden_unprepared(variant.finding))
            return hide_variant_outcome(outcome, variant.finding)

        return run

    def make_variant_runner(
        self, run_step: StepRunner, image: StepImage, variant: HiddenVariant
    ) -> RunStep:
        """The runner of each step in a container of its own from ``image``, sealed, with a copy
        of the spec folder the checkout's containers see, the proof's files the variant replaces
        left out and the variant's files in, bound read-only over the folder in that container
        alone; the copy is dropped however the run ends. Its runs raise :class:`TreeFailed` or
        :class:`SpecCopyFailed` when the copy can't be made."""

        async def run(step: VerificationStep, root: str) -> StepOutcome:
            async with self.enter_variant(image, root, variant) as sealed:
                return await self.make_runner(run_step, sealed)(step, root)

        return run

    @asynccontextmanager
    async def enter_variant(
        self, image: StepImage, root: str, variant: HiddenVariant
    ) -> AsyncIterator[StepImage]:
        """``image`` sealed with a copy of the spec folder the checkout at ``root``'s containers
        see, the proof's files ``variant`` replaces left out and its files in, bound read-only over
        the folder; the copy is dropped however the body ends. Raises :class:`TreeFailed` or
        :class:`SpecCopyFailed` when the copy can't be made."""
        if not isinstance(image, DigestSteps):
            yield image
            return
        assert self._site is not None and self._names is not None
        site = self._site
        source = find_variant_source(image, root, variant.folder)
        copy = await site.checkouts.make_workroom(
            site.workspace_id, self._names.number(HIDDEN_VARIANT)
        )
        try:
            await site.spec_copies.write_variant(copy, source, variant)
            yield build_variant_image(image, root, variant.folder, copy)
        finally:
            await clean_up(site.checkouts.drop(copy))

    @asynccontextmanager
    async def enter_hidden(
        self, image: StepImage, root: str, files: Mapping[str, str], variables: Mapping[str, str]
    ) -> AsyncIterator[StepImage]:
        """``image`` sealed with a hidden set's ``files`` written into a workroom of their own,
        bound read-only over the hidden folder of the checkout at ``root``, and ``variables`` its
        only ones; the workroom is dropped however the body ends. Raises :class:`TreeFailed` or
        :class:`SpecCopyFailed` when the files can't be laid out."""
        if not isinstance(image, DigestSteps):
            yield image
            return
        assert self._site is not None and self._names is not None
        site = self._site
        directory = await site.checkouts.make_workroom(
            site.workspace_id, self._names.number(HIDDEN_SET)
        )
        try:
            await site.spec_copies.write_hidden(directory, files)
            yield replace(build_hidden_image(image, root, directory), variables=variables)
        finally:
            await clean_up(site.checkouts.drop(directory))

    async def add_kept_directory(self, image: StepImage, name: str) -> StepImage:
        """``image`` with the workspace's directory ``name``, whose files outlast the run, bound
        writable at ``KEPT_TARGET``; as it is for steps refused."""
        if not isinstance(image, DigestSteps):
            return image
        assert self._site is not None
        kept = await self._site.checkouts.keep_directory(self._site.workspace_id, name)
        return add_step_binds(image, (BindMount(kept, KEPT_TARGET, "writable"),))

    async def run_set_up[R](self, checkout: SetUpCheckout, work: SetUpWork[R]) -> SetupUnpassed | R:
        """Run ``checkout``'s setup, if any, alone in a container that writes to the checkout,
        then, if it passed, ``work``'s steps, whose runners write to an overlay; how the setup
        failed, or what the steps returned. Raises :class:`TreeFailed` when the checkout or the
        kept directory can't be made."""
        image = await self._add_kept(checkout.image, checkout.kept)
        async with self.make_checkout(image, checkout.commit, checkout.name) as root:
            steps = CheckoutSteps(root, image, self.make_run_env(), work.make_runner)
            async with work.enter(root):
                unpassed = await _run_setup(steps, checkout.setup)
                return unpassed if unpassed is not None else await work.run_steps(steps)

    async def _add_kept(self, image: StepImage, kept: str | None) -> StepImage:
        return image if kept is None else await self.add_kept_directory(image, kept)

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
    added: AddedVariables = NO_ADDED_VARIABLES


def _add_changed_since(
    variables: Mapping[str, str], changed_since: str | None
) -> Mapping[str, str]:
    if changed_since is None:
        return variables
    return {**variables, CHANGED_SINCE_VARIABLE: changed_since}


async def _find_variables(digest_run: DigestRun) -> Mapping[str, str]:
    if digest_run.image.isolation == "sealed":
        return {}
    return {**await digest_run.env.find(), **digest_run.added.others}


def _run_from_digest(digest_run: DigestRun, run_step: StepRunner) -> RunStep:
    site, image = digest_run.site, digest_run.image

    async def run(step: VerificationStep, root: str) -> StepOutcome:
        mounts = ProofMounts(root, site.mirror, digest_run.mode)
        run_site = site.run
        try:
            found = await _find_variables(digest_run)
            variables = _add_changed_since(found, digest_run.added.changed_since)
            step_run = StepRun(
                site.workspace_id,
                run_site.orbit_id,
                run_site.memory.pod,
                variables,
                site.test_access,
                site.tmp_size,
            )
            spec = build_image_spec(step_run, image, mounts)
            container = StepContainer(run_site, spec, root)
            return await run_step_in_container(container, step, run_step)
        except RuntimeFailed as error:
            return StepFailed(str(error))

    return run
