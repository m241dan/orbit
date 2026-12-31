import asyncio
from dataclasses import dataclass, field

import pytest

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import SetupRunners, TreeFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tree_setup import SetupSite, make_setup_runners
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.step_images import DigestSteps, StepImage
from orbit.agent.domain.verification import (
    KILL_RETRIES,
    StepFailed,
    StepKilled,
    VerificationStep,
    word_kill,
    word_retry,
)
from orbit.protocol import Event, Notice
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from tests.habitat_fakes import SLICE_ID, FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_hosts import MIRROR, built, opening, proven_store, tree_tracking
from tests.habitat_path import prove_habitat

SETUP = Setup(command=("sh", "tools/setup.sh"))
STEP = VerificationStep("setup", ("sh", "tools/setup.sh"))
TREE = "/state/checkouts/w1/coder"
RECIPE_SLICE = "sha256:slice-protoc"


@dataclass
class Trees:
    steps: PlacedSteps = field(default_factory=PlacedSteps)
    record: HabitatRecord | None = field(
        default_factory=lambda: prove_habitat("w1", None, ("Dockerfile",))
    )
    runtime: FakeBuildRuntime = field(default_factory=FakeBuildRuntime)
    slots: CheckSlots = field(default_factory=lambda: CheckSlots(1))
    events: list[Event] = field(default_factory=list)
    prepared: list[str] = field(default_factory=list)
    prepare_failure: str | None = None
    written: StepImage | None = None

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def prepare(self, root: str) -> StepImage | None:
        self.prepared.append(root)
        if self.prepare_failure is not None:
            raise TreeFailed(self.prepare_failure)
        return self.written

    @property
    def seat(self) -> CheckSeat:
        return CheckSeat(lambda: self.slots, "w1", lambda: BACKGROUND)

    @property
    def runners(self) -> SetupRunners:
        site = ContainerSite(
            RunSite(self.runtime, addresses=RunAddresses()),
            "w1",
            MIRROR,
            lambda: self.record,
            FakeCheckouts(),
        )
        images = StepImages(site)
        return make_setup_runners(
            SetupSite(images, self.steps, self.seat, self.publish, self.prepare)
        )


async def test_a_setup_runs_in_a_container_from_the_slice_with_its_tree_writable() -> None:
    trees = Trees()
    assert await trees.runners.tree(SETUP, TREE) is None
    assert await trees.runners.copy(SETUP, "/copies/one") is None

    assert [(run.name, run.root) for run in trees.steps.runs] == [
        ("setup", TREE),
        ("setup", "/copies/one"),
    ]
    assert trees.record is not None
    mirror = BindMount(MIRROR, MIRROR, "read-only")
    assert [(spec.image, spec.binds) for _, spec in trees.runtime.started] == [
        (trees.record.slice_digest, (BindMount(path, path, "writable"), mirror))
        for path in (TREE, "/copies/one")
    ]


async def test_the_trees_setup_readies_its_tree_first_and_a_copys_doesnt() -> None:
    trees = Trees()
    assert await trees.runners.tree(SETUP, TREE) is None
    assert await trees.runners.copy(SETUP, "/copies/one") is None

    assert trees.prepared == [TREE]


async def test_a_tree_readied_with_a_recipe_sets_up_and_is_marked_on_its_image() -> None:
    trees = Trees(written=DigestSteps(RECIPE_SLICE))
    assert await trees.runners.tree(SETUP, TREE) is None

    assert [spec.image for _, spec in trees.runtime.started] == [RECIPE_SLICE]
    assert await trees.runners.mark(TREE) == RECIPE_SLICE


async def test_a_tree_that_cant_be_readied_runs_no_setup() -> None:
    trees = Trees(prepare_failure="disk full")
    with pytest.raises(TreeFailed, match="disk full"):
        await trees.runners.tree(SETUP, TREE)

    assert trees.runtime.started == []


async def test_a_trees_mark_readies_it_and_is_none_on_the_workspaces_own_image() -> None:
    trees = Trees()
    assert await trees.runners.mark(TREE) is None

    assert trees.prepared == [TREE]
    assert trees.runtime.started == []


async def test_a_tree_that_cant_be_readied_gets_no_mark() -> None:
    trees = Trees(prepare_failure="disk full")
    with pytest.raises(TreeFailed, match="disk full"):
        await trees.runners.mark(TREE)


async def test_a_failed_setup_says_what_it_printed_trimmed() -> None:
    trees = Trees(PlacedSteps({"setup": StepFailed("\nuv: no network\n", 2)}))
    assert await trees.runners.tree(SETUP, TREE) == "uv: no network"
    assert await trees.runners.copy(SETUP, TREE) == "uv: no network"


async def test_a_setup_is_refused_while_the_habitat_was_never_proven() -> None:
    trees = Trees(record=None)
    assert await trees.runners.tree(SETUP, TREE) == word_work_refusal(HABITAT_NOT_READY)
    assert trees.runtime.started == []


async def test_a_killed_setup_runs_again_for_the_tree_and_once_for_a_copy() -> None:
    trees = Trees(PlacedSteps({"setup": StepKilled("")}))
    assert await trees.runners.tree(SETUP, TREE) == word_kill(STEP)
    assert len(trees.steps.runs) == KILL_RETRIES + 1
    assert trees.events == [
        Notice(message=word_retry(STEP, retry)) for retry in range(1, KILL_RETRIES + 1)
    ]

    trees.steps.runs.clear()
    assert await trees.runners.copy(SETUP, TREE) == word_kill(STEP)
    assert len(trees.steps.runs) == 1


async def test_the_trees_setup_waits_for_a_check_slot_and_a_copys_doesnt() -> None:
    trees = Trees()
    async with trees.seat.hold("ahead"):
        setting_up = asyncio.ensure_future(trees.runners.tree(SETUP, TREE))
        assert await trees.runners.copy(SETUP, "/copies/one") is None
        assert [run.root for run in trees.steps.runs] == ["/copies/one"]
    assert await setting_up is None
    assert [run.root for run in trees.steps.runs] == ["/copies/one", TREE]


async def test_a_hosts_tree_runs_its_setup_in_the_habitat() -> None:
    runtime, steps, tree = FakeBuildRuntime(), PlacedSteps(), tree_tracking("Dockerfile")
    session, _, _ = opening(runtime, steps, tree=tree, store=proven_store())
    await built(session)
    assert tree.setup_runners is not None
    runtime.started.clear()

    assert await tree.setup_runners.tree(SETUP, TREE) is None

    await session.close()
    assert [(spec.image, spec.binds[0]) for _, spec in runtime.started] == [
        (SLICE_ID, BindMount(TREE, TREE, "writable"))
    ]
