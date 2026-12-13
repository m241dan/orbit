"""Refusing a coder's change to the habitat's Dockerfile at landing: a landing whose changes
include it is refused, its commit kept in the tree and the base unchanged, as is work that waited
under a hold on merges as the hold lifts; with habitats off, or with a change to another
Dockerfile, the work lands as it would."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.habitats import HABITAT_DOCKERFILE_REFUSAL, HabitatOrigin, start_habitat
from orbit.agent.domain.merge_holds import BlockingTask
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import BUGS_REVIEWER, Event, TaskMerged, TaskSpec
from orbit.tracing import NoTelemetry
from tests.agent_fakes import ROLES, FakeHalt, checking, claims_done, desk_for
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.merge_hold_helpers import NO_REVIEW, LandingTree
from tests.waiting import eventually

HABITAT_DOCKERFILE = "deploy/Containerfile"
LINT = VerificationStep(name="Lint", command=("ruff", "check"))
NOW = datetime(2026, 12, 1, tzinfo=UTC)
CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d", "Fix the crash", None)


class Recording:
    """Publishing that keeps every event."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)


@dataclass
class Landing:
    """A work lane on ``task_ids``, each claimed done, landing in ``tree``, with the ``holds``
    on its merges, none on unless put on, publishing to ``seen``."""

    lane: WorkLane
    tasks: Tasks
    task_ids: list[str]
    tree: LandingTree
    holds: MergeHolds
    seen: Recording

    async def run(self) -> None:
        """Run the tasks to their end."""
        assert await asyncio.wait_for(self.lane.run(), 5) == "finished"

    def merges(self) -> list[TaskMerged]:
        return [event for event in self.seen.events if isinstance(event, TaskMerged)]


async def habitat_rebuilds(tree: LandingTree, seen: Recording) -> HabitatRebuilds:
    """The rebuilds of a habitat built from :data:`HABITAT_DOCKERFILE`, its record in place."""
    detection = HabitatDetection(DetectionParts("w1", None, tree, None, seen))
    origin = HabitatOrigin("repository", HABITAT_DOCKERFILE, None)
    await detection.change(start_habitat("w1", origin, ()))
    site = BuilderSite(
        FakeBuildRuntime(), "tools", FakeCheckouts(), "/mirror", tree, PlacedSteps(), UNCAPPED
    )
    parts = BuilderParts(
        "w1",
        site,
        detection,
        None,
        lambda: (LINT,),
        None,
        lambda event: None,
        lambda: NOW,
        NoTelemetry(),
    )
    return HabitatRebuilds(RebuildParts(detection, HabitatBuilder(parts), tree, None))


async def landing(changes: tuple[str, ...], habitats: bool = True, tasks: int = 1) -> Landing:
    """A lane on ``tasks`` tasks whose work changes the files ``changes``, its habitat built
    from :data:`HABITAT_DOCKERFILE` if ``habitats`` are on."""
    seen = Recording()
    tree = LandingTree(changes=changes)
    board = Tasks(TaskBoard(), seen)
    task_ids = [board.board.add(TaskSpec(prompt=f"Task {n}.")) for n in range(tasks)]
    desk = desk_for(seen, *([claims_done] * tasks), tree=tree, triggers=NO_REVIEW)
    verifier = Verifier(checking((), PlacedSteps()).verification, lambda: (), board, seen, tree)
    hold_parts = HoldParts(
        board, lambda: ROLES, tree, Recording(), None, FakeHalt(), lambda role: None, unrun
    )
    holds = MergeHolds((), 3, hold_parts)
    rebuilds = await habitat_rebuilds(tree, seen) if habitats else None
    lane = WorkLane(desk, board, verifier, Beside(habitats=rebuilds, holds=holds))
    holds.released = lane.release
    return Landing(lane, board, task_ids, tree, holds, seen)


def unrun(name: str, trigger: str) -> None:
    """Run no set again: none holds merges here."""


async def test_a_landing_changing_the_habitat_dockerfile_is_refused_keeping_the_commit() -> None:
    lane = await landing(("src/a.py", HABITAT_DOCKERFILE))

    await lane.run()

    state = lane.tasks.board.get(lane.task_ids[0])
    assert state.status == "unverified"
    assert state.reason == HABITAT_DOCKERFILE_REFUSAL
    assert HABITAT_DOCKERFILE_REFUSAL == (
        "Only the habitat builder changes the habitat Dockerfile; ask for what you need with "
        "needs_habitat."
    )
    assert lane.tree.base == "base"
    assert len(lane.tree.commits) == 1
    assert lane.tree.asked_changed == [("c0", "c1")]
    assert lane.merges() == []


async def test_a_landing_changing_that_dockerfile_with_habitats_off_lands() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), habitats=False)

    await lane.run()

    assert lane.tasks.board.get(lane.task_ids[0]).status == "completed"
    assert lane.tree.base == "c1"
    assert lane.tree.asked_changed == []


async def test_a_landing_changing_another_dockerfile_lands() -> None:
    lane = await landing(("Dockerfile", "deploy/Containerfile.dev"))

    await lane.run()

    assert lane.tasks.board.get(lane.task_ids[0]).status == "completed"
    assert lane.tree.base == "c1"
    assert [merge.result for merge in lane.merges()] == ["merged"]


async def test_held_work_changing_the_habitat_dockerfile_is_refused_as_the_hold_lifts() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), tasks=2)
    await lane.holds.hold_finding(CRASH, "9", "batch-1")
    await lane.run()
    assert lane.lane.waiting_to_merge == tuple(lane.task_ids)

    await lane.holds.release()
    await eventually(lambda: not lane.lane.waiting_to_merge)

    assert lane.tree.base == "base"
    assert len(lane.tree.commits) == 2
    assert lane.tree.asked_changed == [("base", "c2")]
    assert [(merge.result, merge.detail) for merge in lane.merges()] == [
        ("blocked", HABITAT_DOCKERFILE_REFUSAL),
        ("blocked", HABITAT_DOCKERFILE_REFUSAL),
    ]
