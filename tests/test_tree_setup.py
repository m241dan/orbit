"""Setups of the coder's checkout and of copies: each run as the step ``setup`` in a container from
the habitat's slice with the tree mounted writable, the checkout's holding a check run's slot and
run again when it's killed, and a workspace's host having its agents' tree run them so."""

import asyncio
from dataclasses import dataclass, field

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.ports import SetupRunners
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tree_setup import SetupSite, make_setup_runners
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.step_images import NOT_READY_MESSAGE
from orbit.agent.domain.verification import (
    KILL_RETRIES,
    StepFailed,
    StepKilled,
    VerificationStep,
    describe_kill,
    describe_retry,
)
from orbit.protocol import Event, Notice
from tests.habitat_fakes import SLICE_ID, FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_hosts import MIRROR, built, opening, proven_store, tree_tracking
from tests.habitat_path import prove_habitat

SETUP = Setup(command=("sh", "tools/setup.sh"))
STEP = VerificationStep("setup", ("sh", "tools/setup.sh"))
TREE = "/state/checkouts/w1/coder"


@dataclass
class Trees:
    """Where trees are set up: in containers ``runtime`` starts from the habitat ``record``
    holds, if any, their steps played by ``steps``, holding a slot of the one in ``slots``, the
    ``events`` published recorded."""

    steps: PlacedSteps = field(default_factory=PlacedSteps)
    record: HabitatRecord | None = field(
        default_factory=lambda: prove_habitat("w1", None, ("Dockerfile",))
    )
    runtime: FakeBuildRuntime = field(default_factory=FakeBuildRuntime)
    slots: CheckSlots = field(default_factory=lambda: CheckSlots(1))
    events: list[Event] = field(default_factory=list)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    @property
    def seat(self) -> CheckSeat:
        return CheckSeat(lambda: self.slots, "w1", lambda: BACKGROUND)

    @property
    def runners(self) -> SetupRunners:
        site = ContainerSite(
            RunSite(self.runtime), "w1", MIRROR, lambda: self.record, FakeCheckouts()
        )
        return make_setup_runners(SetupSite(StepImages(site), self.steps, self.seat, self.publish))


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


async def test_a_failed_setup_says_what_it_printed_trimmed() -> None:
    trees = Trees(PlacedSteps({"setup": StepFailed("\nuv: no network\n", 2)}))
    assert await trees.runners.tree(SETUP, TREE) == "uv: no network"
    assert await trees.runners.copy(SETUP, TREE) == "uv: no network"


async def test_a_setup_is_refused_while_the_habitat_was_never_proven() -> None:
    trees = Trees(record=None)
    assert await trees.runners.tree(SETUP, TREE) == NOT_READY_MESSAGE
    assert trees.runtime.started == []


async def test_a_killed_setup_runs_again_for_the_tree_and_once_for_a_copy() -> None:
    trees = Trees(PlacedSteps({"setup": StepKilled("")}))
    assert await trees.runners.tree(SETUP, TREE) == describe_kill(STEP)
    assert len(trees.steps.runs) == KILL_RETRIES + 1
    assert trees.events == [
        Notice(message=describe_retry(STEP, retry)) for retry in range(1, KILL_RETRIES + 1)
    ]

    trees.steps.runs.clear()
    assert await trees.runners.copy(SETUP, TREE) == describe_kill(STEP)
    assert len(trees.steps.runs) == 1


async def test_the_trees_setup_waits_for_a_check_slot_and_a_copys_doesnt() -> None:
    trees = Trees()
    async with trees.seat.hold():
        setting_up = asyncio.ensure_future(trees.runners.tree(SETUP, TREE))
        # Its maker holds the only slot, so waiting for another would never end.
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
