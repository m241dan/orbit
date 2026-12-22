"""The images runs hold: a task's run, a check set's run and a turn each hold the digest they
start from while they last, so a rebuild that supersedes it removes it only once they end, as
the next removal after does."""

import asyncio
from datetime import UTC, datetime

import pytest

from orbit.agent.api import Verification, VerificationStep
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.held_images import HeldImages
from orbit.agent.application.ports import ContainerPlace, RuntimeFailed, StartedContainer
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.step_images import DigestSteps
from orbit.agent.domain.verification import CheckSet, StepOutcome
from orbit.protocol import Event, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    FakeHost,
    FakeStore,
    FakeTree,
    build_desk,
    quiet_set_site,
    trace_as,
)
from tests.claim_fakes import Call, FedLauncher, Feed, Watch, completion
from tests.habitat_fakes import (
    SLICE_ID,
    FakeBuildRuntime,
    FakeCheckouts,
    PlacedSteps,
)
from tests.habitat_hosts import LINT, MIRROR, TESTS, TRACKED, tree_tracking
from tests.waiting import eventually

REBUILT_HABITAT = "sha256:habitat-2"
REBUILT_SLICE = "sha256:slice-2"
CHECKOUT = "/state/checkouts/w1/coder"
PLACE = RunPlace(CHECKOUT, CHECKOUT, ())
"""Where the task's agent works: in the coder's checkout."""
CHECKS = (LINT, TESTS)


class StrictRuntime(FakeBuildRuntime):
    """A build runtime that, as Podman does, refuses to start a container from an image it
    doesn't hold; a start from an image :attr:`gates` names waits for its gate first,
    :attr:`waiting` set once one does."""

    def __init__(self) -> None:
        super().__init__()
        self.gates: dict[str, asyncio.Event] = {}
        self.waiting = asyncio.Event()

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        gate = self.gates.get(spec.image)
        if gate is not None:
            self.waiting.set()
            await gate.wait()
        if spec.image not in self.images:
            raise RuntimeFailed(f"image not known: {spec.image}")
        return await super().start(spec)


class GatedAfterLint(PlacedSteps):
    """Steps that pass, the starts from :data:`SLICE_ID` of ``runtime`` gated by :attr:`between`
    once Lint ran, so the run waits between its two steps, with no container up."""

    def __init__(self, runtime: StrictRuntime) -> None:
        super().__init__()
        self._runtime = runtime
        self.between = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        if step.name == LINT.name:
            self._runtime.gates[SLICE_ID] = self.between
        return outcome


async def ignore(event: Event) -> None:
    return None


async def edits_nothing(root: str) -> object:
    """The tree's fingerprint, which no one changes."""
    return "tree"


async def proven_builder(runtime: FakeBuildRuntime, held: HeldImages) -> HabitatBuilder:
    """A builder for ``w1`` building with ``runtime``, keeping what ``held`` holds, its
    habitat built and proven on :data:`HABITAT_ID` and :data:`SLICE_ID`."""
    tree = tree_tracking(*TRACKED)
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), ignore))
    await detection.detect()
    checkouts = NumberedCheckouts(FakeCheckouts(), "w1")
    run_site = RunSite(runtime, held)
    site = BuilderSite(run_site, "tools", checkouts, MIRROR, tree, PlacedSteps(), UNCAPPED)
    parts = BuilderParts(
        "w1",
        site,
        detection,
        None,
        lambda: (LINT,),
        FakeStore(),
        lambda event: None,
        lambda: datetime(2026, 12, 14, tzinfo=UTC),
    )
    builder = HabitatBuilder(parts)
    await rebuild(builder)
    return builder


async def rebuild(builder: HabitatBuilder) -> None:
    """Build with ``builder`` and wait for the build, and its removal, to end."""
    builder.start("asked")
    await eventually(lambda: builder.activity == "idle", poll=0)


def record_of(builder: HabitatBuilder) -> HabitatRecord | None:
    return builder._parts.detection.record


def site_of(runtime: FakeBuildRuntime, builder: HabitatBuilder, held: HeldImages) -> ContainerSite:
    """Where steps run from the slice ``builder``'s habitat was last proven on, in containers
    of ``runtime``, holding their digest in ``held``."""
    return ContainerSite(
        RunSite(runtime, held), "w1", MIRROR, lambda: record_of(builder), FakeCheckouts()
    )


def task_run(steps: PlacedSteps, site: ContainerSite) -> AgentRun:
    """A coder's run of a task it claims done at once, verified with :data:`CHECKS` run by
    ``steps`` at ``site``."""

    async def plays(call: Call, feed: Feed, watch: Watch) -> TurnEndReason:
        await call("get_task")
        feed(completion())
        await call("complete_task", summary="done")
        return "completed"

    watch = Watch()
    host = FakeHost()
    desk, _ = build_desk(
        ignore,
        host=host,
        task_checks=CHECKS,
        launchers={CLAUDE: FedLauncher(host, plays, watch)},
    )
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    tasks = Tasks(board, ignore)
    verifier = Verifier(Verification(steps, edits_nothing), lambda: CHECKS, tasks, ignore)
    verifier.images = StepImages(site)
    run = watch.run = AgentRun(task_id, tasks, verifier, desk)
    return run


def rebuilt_on_new_images(runtime: FakeBuildRuntime) -> None:
    """Have ``runtime``'s next build and slice give new images."""
    runtime.habitat_id, runtime.slice_id = REBUILT_HABITAT, REBUILT_SLICE


def find_step_images(runtime: FakeBuildRuntime) -> list[str]:
    """The images ``runtime`` started containers on :data:`CHECKOUT` from, in order: the steps',
    as a proof's mount a checkout of its own."""
    return [
        spec.image
        for _, spec in runtime.started
        if any(bind.source == CHECKOUT for bind in spec.binds)
    ]


async def test_a_verification_keeps_its_slice_as_a_rebuild_between_its_steps_supersedes_it() -> (
    None
):
    runtime, held = StrictRuntime(), HeldImages()
    builder = await proven_builder(runtime, held)
    steps = GatedAfterLint(runtime)
    running = asyncio.ensure_future(
        task_run(steps, site_of(runtime, builder, held)).run("base", CHECKOUT, place=PLACE)
    )
    await asyncio.wait_for(runtime.waiting.wait(), 10)

    rebuilt_on_new_images(runtime)
    await rebuild(builder)
    steps.between.set()
    outcome = await asyncio.wait_for(running, 10)

    assert outcome.status == "completed"
    assert [run.name for run in steps.runs] == ["Lint", "Tests"]
    assert find_step_images(runtime) == [SLICE_ID, SLICE_ID]


async def test_a_slice_a_finished_run_held_goes_with_the_next_removal() -> None:
    runtime, held = StrictRuntime(), HeldImages()
    builder = await proven_builder(runtime, held)
    steps = GatedAfterLint(runtime)
    running = asyncio.ensure_future(
        task_run(steps, site_of(runtime, builder, held)).run("base", CHECKOUT, place=PLACE)
    )
    await asyncio.wait_for(runtime.waiting.wait(), 10)
    rebuilt_on_new_images(runtime)
    await rebuild(builder)
    steps.between.set()
    await asyncio.wait_for(running, 10)

    await builder.remove_superseded()

    assert held.held == frozenset()
    assert set(runtime.images) == {REBUILT_HABITAT, REBUILT_SLICE}


def unclaimed_check(steps: PlacedSteps, site: ContainerSite) -> asyncio.Future[object]:
    """A check of a task with no claimed image, as a landing's recheck makes, of
    :data:`CHECKS` run by ``steps`` at ``site``, started."""
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt="a"))
    verifier = Verifier(
        Verification(steps, edits_nothing), lambda: CHECKS, Tasks(board, ignore), ignore
    )
    verifier.images = StepImages(site)
    return asyncio.ensure_future(verifier.check(task_id, None, CHECKOUT))


async def test_a_check_with_no_claimed_image_holds_the_slice_it_chose_until_it_ends() -> None:
    runtime, held = StrictRuntime(), HeldImages()
    builder = await proven_builder(runtime, held)
    steps = GatedAfterLint(runtime)
    checking = unclaimed_check(steps, site_of(runtime, builder, held))
    await asyncio.wait_for(runtime.waiting.wait(), 10)

    assert held.held == {SLICE_ID}
    steps.between.set()
    assert await asyncio.wait_for(checking, 10) is None
    assert held.held == frozenset()


async def test_a_recheck_keeps_its_slice_as_a_rebuild_between_its_steps_supersedes_it() -> None:
    runtime, held = StrictRuntime(), HeldImages()
    builder = await proven_builder(runtime, held)
    steps = GatedAfterLint(runtime)
    checking = unclaimed_check(steps, site_of(runtime, builder, held))
    await asyncio.wait_for(runtime.waiting.wait(), 10)

    rebuilt_on_new_images(runtime)
    await rebuild(builder)
    steps.between.set()

    assert await asyncio.wait_for(checking, 10) is None
    assert [run.name for run in steps.runs] == ["Lint", "Tests"]
    assert find_step_images(runtime) == [SLICE_ID, SLICE_ID]


def set_runs_at(site: ContainerSite, steps: PlacedSteps) -> SetRuns:
    """The runs of the set ``slow``, with :data:`CHECKS` run by ``steps`` at ``site``."""
    tree = FakeTree()
    tree.setup = Setup(command=("uv", "sync"))
    set_site = quiet_set_site(tree, steps, ignore, StepImages(site))
    return SetRuns((CheckSet("slow", CHECKS),), set_site, trace_as(SetTracing))


async def test_a_check_sets_run_holds_its_slice_while_it_runs() -> None:
    runtime, held = FakeBuildRuntime(), HeldImages()
    builder = await proven_builder(runtime, held)
    steps = PlacedSteps()
    steps.gate = asyncio.Event()
    runs = set_runs_at(site_of(runtime, builder, held), steps)
    runs.run("slow", "slow")
    await eventually(lambda: steps.runs)

    assert held.held == {SLICE_ID}
    steps.gate.set()
    await eventually(lambda: not runs.agents)
    await runs.close()
    assert [run.name for run in steps.runs] == ["setup", "Lint", "Tests"]
    assert held.held == frozenset()


def test_steps_refused_hold_no_digest() -> None:
    images = StepImages()

    with images.hold_image(images.choose_image()):
        assert images.held == frozenset()


def test_steps_run_from_a_digest_hold_it_at_their_site() -> None:
    held = HeldImages()
    images = StepImages(
        ContainerSite(
            RunSite(FakeBuildRuntime(), held), "w1", MIRROR, lambda: None, FakeCheckouts()
        )
    )

    with images.hold_image(DigestSteps(SLICE_ID)):
        assert images.held == held.held == {SLICE_ID}


def test_a_digest_held_twice_is_held_until_both_release_it() -> None:
    held = HeldImages()

    with held.hold(SLICE_ID):
        with held.hold(SLICE_ID):
            pass
        assert held.held == {SLICE_ID}

    assert held.held == frozenset()


def test_a_digest_is_released_when_its_holder_fails() -> None:
    held = HeldImages()

    with pytest.raises(RuntimeError), held.hold(SLICE_ID):
        raise RuntimeError

    assert held.held == frozenset()
