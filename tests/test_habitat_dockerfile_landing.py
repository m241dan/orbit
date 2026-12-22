"""Refusing a coder's change to the habitat's Dockerfile at landing: a landing whose changes
include it is refused, its commits set aside under a ref and the base unchanged, so no later
landing carries them, as is work that waited under a hold on merges as the hold lifts, and a
landing that repoints the config's ``[habitat]`` Dockerfile or whose commits add one detection
would pick before it; a fix landing on such waiting work sets the work aside, told of as
blocked, and lands alone; with habitats off, with a change to another Dockerfile, or under a
Dockerfile only the checkout's config names, the work lands as it would."""

import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.landing import Lander
from orbit.agent.application.landing import Landing as Landed
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.coder_tree import word_conflict_set_aside
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import (
    HABITAT_CONFIG_REFUSAL,
    HABITAT_DOCKERFILE_REFUSAL,
    HabitatOrigin,
    HabitatRecord,
    LandingChange,
    start_habitat,
)
from orbit.agent.domain.merge_holds import BlockingTask
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import BUGS_REVIEWER, Event, TaskMerged, TaskSpec
from orbit.tracing import NoTelemetry
from tests.agent_fakes import (
    ROLES,
    STEP,
    FakeHalt,
    FakeStore,
    FakeTree,
    Steps,
    beside_for,
    checking,
    claims_done,
    desk_for,
    local_step_images,
    verified,
    verifier_of,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.history_tree import ROOT, HistoryTree
from tests.local_runtime import LOCAL_SLICE_ID
from tests.merge_hold_helpers import NO_REVIEW
from tests.waiting import eventually

HABITAT_DOCKERFILE = "deploy/Containerfile"
DEPLOYED = HabitatOrigin("configured", HABITAT_DOCKERFILE, None)
DEPLOYED_FILES = {
    HABITAT_DOCKERFILE: "FROM python\n",
    CONFIG_PATH: f'[habitat]\ndockerfile = "{HABITAT_DOCKERFILE}"\n',
}
ROOTED = HabitatOrigin("repository", "Dockerfile", None)
MISSING = HabitatOrigin("configured", None, None)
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
    tree: HistoryTree
    holds: MergeHolds
    seen: Recording

    async def run(self) -> None:
        """Run the tasks to their end."""
        assert await asyncio.wait_for(self.lane.run(), 5) == "finished"

    def merges(self) -> list[TaskMerged]:
        return [event for event in self.seen.events if isinstance(event, TaskMerged)]

    def told(self) -> list[tuple[str, str, str]]:
        """Each task's merge as told: its id, result and detail, in order."""
        return [(merge.task_id, merge.result, merge.detail) for merge in self.merges()]


async def habitat_rebuilds(
    tree: HistoryTree, seen: Recording, origin: HabitatOrigin, config: HabitatConfig | None
) -> HabitatRebuilds:
    """The rebuilds of a habitat from ``origin``, its record in place, detected with the
    project's ``[habitat]`` table ``config``."""
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), seen))
    await detection.change(start_habitat("w1", origin, ()))
    site = BuilderSite(
        RunSite(FakeBuildRuntime()),
        "tools",
        NumberedCheckouts(FakeCheckouts(), "w1"),
        "/mirror",
        tree,
        PlacedSteps(),
        UNCAPPED,
    )
    parts = BuilderParts(
        "w1",
        site,
        detection,
        None,
        lambda: (LINT,),
        FakeStore(),
        lambda event: None,
        lambda: NOW,
        NoTelemetry(),
    )
    return HabitatRebuilds(RebuildParts(detection, HabitatBuilder(parts), tree, config))


def prove_origin(origin: HabitatOrigin) -> HabitatRecord:
    """``w1``'s habitat from ``origin``, proven, as the habitat of a workspace whose coder
    works is."""
    return replace(start_habitat("w1", origin, ()), state="proven", slice_digest=LOCAL_SLICE_ID)


async def landing(
    *changes: tuple[str, ...],
    habitats: bool = True,
    queued: int | None = None,
    origin: HabitatOrigin = DEPLOYED,
    config: HabitatConfig | None = None,
) -> Landing:
    """A lane whose tasks' work each changes the files of one of ``changes``, in turn, the first
    ``queued`` of them, all unless given, on the board and the rest for tasks added later, its
    habitat from ``origin``, by default the configured :data:`HABITAT_DOCKERFILE` the base
    tracks as :data:`DEPLOYED_FILES` says, detected with the ``[habitat]`` table ``config``,
    if ``habitats`` are on."""
    seen = Recording()
    tree = HistoryTree(*changes)
    tree.lasting = dict(DEPLOYED_FILES)
    board = Tasks(TaskBoard(), seen)
    count = len(changes) if queued is None else queued
    task_ids = [board.board.add(TaskSpec(prompt=f"Task {n}.")) for n in range(count)]
    desk = desk_for(
        seen,
        *([claims_done] * len(changes)),
        tree=tree,
        triggers=NO_REVIEW,
        habitat_record=lambda: prove_origin(origin),
    )
    verifier = Verifier(checking((), PlacedSteps()).verification, lambda: (), board, seen, tree)
    hold_parts = HoldParts(
        board, lambda: ROLES, tree, Recording(), FakeStore(), FakeHalt(), lambda role: None, unrun
    )
    holds = MergeHolds((), 3, hold_parts)
    rebuilds = await habitat_rebuilds(tree, seen, origin, config) if habitats else None
    lane = WorkLane(desk, board, verifier, beside_for(desk, board, habitats=rebuilds, holds=holds))
    holds.released = lane.release
    return Landing(lane, board, task_ids, tree, holds, seen)


def unrun(name: str, trigger: str) -> None:
    """Run no set again: none holds merges here."""


async def test_a_landing_changing_the_habitat_dockerfile_is_refused_setting_it_aside() -> None:
    lane = await landing(("src/a.py", HABITAT_DOCKERFILE))

    await lane.run()

    state = lane.tasks.board.get(lane.task_ids[0])
    assert state.status == "unverified"
    assert state.reason == HABITAT_DOCKERFILE_REFUSAL
    assert HABITAT_DOCKERFILE_REFUSAL == (
        "Only the habitat builder changes the habitat Dockerfile; ask for what you need with "
        "needs_habitat."
    )
    assert lane.tree.base == ROOT
    assert lane.tree.tip == ROOT
    assert lane.tree.kept == {"refs/orbit/set-aside/c1": "c1"}
    assert lane.tree.set_asides == [(ROOT, "c1")]
    assert lane.merges() == []
    assert [task.id for task in lane.tasks.board.tasks] == lane.task_ids


async def test_a_refused_commit_never_reaches_the_base_with_the_next_landing() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), ("src/b.py",))

    await lane.run()

    first, second = (lane.tasks.board.get(task_id) for task_id in lane.task_ids)
    assert (first.status, first.reason) == ("unverified", HABITAT_DOCKERFILE_REFUSAL)
    assert second.status == "completed"
    assert lane.tree.contents(lane.tree.base) == {"src/b.py"}
    assert lane.told() == [(second.id, "merged", "")]


async def test_a_landing_changing_that_dockerfile_without_rebuilds_lands() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), habitats=False)

    await lane.run()

    assert lane.tasks.board.get(lane.task_ids[0]).status == "completed"
    assert lane.tree.base == "c1"
    assert lane.tree.asked_changed == [("base", "c1")]  # For the checks' config alone.


async def test_a_landing_changing_another_dockerfile_lands() -> None:
    lane = await landing(("Dockerfile", "deploy/Containerfile.dev"))

    await lane.run()

    assert lane.tasks.board.get(lane.task_ids[0]).status == "completed"
    assert lane.tree.base == "c1"
    assert [merge.result for merge in lane.merges()] == ["merged"]


async def test_a_landing_asks_only_of_the_dockerfiles_config_and_files_it_changed() -> None:
    lane = await landing(("src/a.py", "src/b.py"))

    await lane.run()

    asked = {path for _, paths in lane.tree.asked_found for path in paths}
    assert lane.tree.base == "c1"
    assert asked == {
        CONFIG_PATH,
        "Containerfile",
        "Dockerfile",
        HABITAT_DOCKERFILE,
        "src/a.py",
        "src/b.py",
    }


async def test_a_landing_adding_a_dockerfile_and_repointing_the_config_to_it_is_refused() -> None:
    lane = await landing(("dev/Containerfile", CONFIG_PATH))
    lane.tree.files = {("c1", CONFIG_PATH): '[habitat]\ndockerfile = "dev/Containerfile"\n'}

    await lane.run()

    state = lane.tasks.board.get(lane.task_ids[0])
    assert (state.status, state.reason) == ("unverified", HABITAT_CONFIG_REFUSAL)
    assert lane.tree.base == ROOT
    assert lane.tree.tip == ROOT
    assert lane.tree.kept == {"refs/orbit/set-aside/c1": "c1"}
    assert lane.merges() == []


async def test_a_landing_changing_other_config_keys_lands() -> None:
    lane = await landing((CONFIG_PATH,))
    lane.tree.files = {
        ("c1", CONFIG_PATH): DEPLOYED_FILES[CONFIG_PATH] + 'inputs = ["tools.txt"]\n'
    }

    await lane.run()

    assert lane.tasks.board.get(lane.task_ids[0]).status == "completed"
    assert lane.tree.base == "c1"


async def test_a_landing_adding_a_root_containerfile_beside_a_root_dockerfile_is_refused() -> None:
    lane = await landing(("Containerfile",), origin=ROOTED)
    lane.tree.lasting = {"Dockerfile": "FROM python\n"}

    await lane.run()

    state = lane.tasks.board.get(lane.task_ids[0])
    assert (state.status, state.reason) == ("unverified", HABITAT_DOCKERFILE_REFUSAL)
    assert lane.tree.base == ROOT
    assert lane.tree.tip == ROOT
    assert lane.tree.kept == {"refs/orbit/set-aside/c1": "c1"}
    assert lane.merges() == []


async def test_a_landing_beside_a_root_dockerfile_changing_other_files_lands() -> None:
    lane = await landing(("dev/Containerfile", "src/a.py"), origin=ROOTED)
    lane.tree.lasting = {"Dockerfile": "FROM python\n"}

    await lane.run()

    assert lane.tasks.board.get(lane.task_ids[0]).status == "completed"
    assert lane.tree.base == "c1"


@pytest.mark.parametrize(
    "lasting",
    [
        {"Dockerfile": "FROM python\n", HABITAT_DOCKERFILE: "FROM python\n"},
        {
            "Dockerfile": "FROM python\n",
            HABITAT_DOCKERFILE: "FROM python\n",
            CONFIG_PATH: '[checks]\nlint = "ruff"\n',
        },
    ],
)
async def test_a_landing_lands_under_a_dockerfile_configured_only_in_the_checkout(
    lasting: dict[str, str],
) -> None:
    lane = await landing(("src/a.py",), config=HabitatConfig(dockerfile=HABITAT_DOCKERFILE))
    lane.tree.lasting = lasting

    await lane.run()

    assert lane.tasks.board.get(lane.task_ids[0]).status == "completed"
    assert lane.tree.base == "c1"


async def test_a_landing_adding_a_dockerfile_configured_only_in_the_checkout_is_refused() -> None:
    lane = await landing(
        ("dev/Containerfile",),
        origin=MISSING,
        config=HabitatConfig(dockerfile="dev/Containerfile"),
    )
    lane.tree.lasting = {}

    await lane.run()

    state = lane.tasks.board.get(lane.task_ids[0])
    assert (state.status, state.reason) == ("unverified", HABITAT_DOCKERFILE_REFUSAL)
    assert lane.tree.base == ROOT
    assert lane.tree.kept == {"refs/orbit/set-aside/c1": "c1"}


async def test_a_fix_on_waiting_work_adding_a_root_containerfile_lands_alone() -> None:
    lane = await landing(("Containerfile",), ("src/b.py",), origin=ROOTED)
    lane.tree.lasting = {"Dockerfile": "FROM python\n"}
    waiting, fix = lane.task_ids
    await lane.holds.hold_finding(CRASH, fix, "batch-1")

    await lane.run()

    assert lane.tasks.board.get(fix).status == "completed"
    assert lane.lane.waiting_to_merge == ()
    assert lane.tree.contents(lane.tree.base) == {"src/b.py"}
    assert lane.tree.kept == {"refs/orbit/set-aside/c2": "c2"}
    assert lane.told() == [
        (waiting, "blocked", HABITAT_DOCKERFILE_REFUSAL),
        (fix, "merged", ""),
    ]


async def test_held_work_changing_the_habitat_dockerfile_is_refused_as_the_hold_lifts() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), (HABITAT_DOCKERFILE,))
    await lane.holds.hold_finding(CRASH, "9", "batch-1")
    await lane.run()
    assert lane.lane.waiting_to_merge == tuple(lane.task_ids)

    await lane.holds.release()
    await eventually(lambda: not lane.lane.waiting_to_merge)

    assert lane.tree.base == ROOT
    assert lane.tree.tip == ROOT
    assert lane.tree.kept == {"refs/orbit/set-aside/c2": "c2"}
    assert lane.tree.asked_changed == [(ROOT, "c2")]
    assert lane.told() == [
        (lane.task_ids[0], "blocked", HABITAT_DOCKERFILE_REFUSAL),
        (lane.task_ids[1], "blocked", HABITAT_DOCKERFILE_REFUSAL),
    ]


async def test_released_work_refused_never_reaches_the_base_with_the_next_landing() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), ("src/b.py",), queued=1)
    await lane.holds.hold_finding(CRASH, "9", "batch-1")
    await lane.run()
    await lane.holds.release()
    await eventually(lambda: not lane.lane.waiting_to_merge)

    later = lane.tasks.board.add(TaskSpec(prompt="Task 1."))
    await lane.run()

    assert lane.tasks.board.get(later).status == "completed"
    assert lane.tree.contents(lane.tree.base) == {"src/b.py"}
    assert lane.told() == [
        (lane.task_ids[0], "blocked", HABITAT_DOCKERFILE_REFUSAL),
        (later, "merged", ""),
    ]


async def test_a_fix_on_waiting_work_that_changed_the_dockerfile_lands_alone() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), ("src/a.py",))
    waiting, fix = lane.task_ids
    await lane.holds.hold_finding(CRASH, fix, "batch-1")

    await lane.run()

    state = lane.tasks.board.get(fix)
    assert (state.status, state.reason) == ("completed", "")
    assert lane.lane.waiting_to_merge == ()
    assert lane.tree.contents(lane.tree.base) == {"src/a.py"}
    assert lane.tree.kept == {"refs/orbit/set-aside/c2": "c2"}
    assert lane.told() == [
        (waiting, "blocked", HABITAT_DOCKERFILE_REFUSAL),
        (fix, "merged", ""),
    ]


async def test_a_fix_conflicting_without_the_refused_work_beneath_is_set_aside_with_it() -> None:
    lane = await landing((HABITAT_DOCKERFILE,), ("src/a.py",))
    lane.tree.replay = "dropped"
    waiting, fix = lane.task_ids
    await lane.holds.hold_finding(CRASH, fix, "batch-1")

    await lane.run()

    assert lane.tasks.board.get(fix).status == "completed"
    assert lane.lane.waiting_to_merge == ()
    assert lane.tree.base == ROOT
    assert lane.tree.tip == ROOT
    assert lane.told() == [
        (waiting, "blocked", HABITAT_DOCKERFILE_REFUSAL),
        (fix, "conflict", word_conflict_set_aside("refs/orbit/set-aside/c2")),
    ]


async def test_a_fix_changing_the_dockerfile_on_waiting_work_is_refused_alone() -> None:
    lane = await landing(("src/a.py",), (HABITAT_DOCKERFILE,))
    waiting, fix = lane.task_ids
    await lane.holds.hold_finding(CRASH, fix, "batch-1")

    await lane.run()

    state = lane.tasks.board.get(fix)
    assert (state.status, state.reason) == ("unverified", HABITAT_DOCKERFILE_REFUSAL)
    assert lane.lane.waiting_to_merge == (waiting,)
    assert lane.tree.base == ROOT
    assert lane.tree.tip == "c1"
    assert lane.told() == []


def refuse_the_dockerfile(change: LandingChange) -> str | None:
    """Refuse a landing that changed :data:`HABITAT_DOCKERFILE`."""
    return HABITAT_DOCKERFILE_REFUSAL if HABITAT_DOCKERFILE in change.changed else None


async def land_alone_over_refused_work(steps: Steps) -> tuple[Recording, Landed]:
    """A fix landed with ``steps`` verifying it over waiting work that changed the habitat
    Dockerfile, which is set aside while the fix replays onto the base and merges, and what the
    landing published."""
    seen = Recording()
    tasks = Tasks(TaskBoard(), seen)
    fix = tasks.board.add(TaskSpec(prompt="Fix the crash."))
    tree = FakeTree()
    await tree.prepare(False)
    tree.changed = {FakeTree.base: [HABITAT_DOCKERFILE, "src/a.py"], "c0": ["src/a.py"]}
    verifier = verifier_of(verified(steps), tasks, seen)
    verifier.images = local_step_images()
    lander = Lander(tree, verifier, seen, refuse_the_dockerfile)
    return seen, await lander.land(fix, "Fix the crash", ROOT, "c0", [("waiting", ())])


async def test_a_fix_replayed_without_refused_work_beneath_is_rechecked_before_merging() -> None:
    steps = Steps(False)

    seen, landed = await land_alone_over_refused_work(steps)

    assert steps.runs == ["Unit tests"]
    assert landed.failure == (STEP, "1 test failed")
    assert landed.merged is None
    merges = [(e.task_id, e.result) for e in seen.events if isinstance(e, TaskMerged)]
    assert merges == [("waiting", "blocked")]


async def test_a_fix_replayed_without_refused_work_beneath_that_passes_lands_merged() -> None:
    steps = Steps(True)

    seen, landed = await land_alone_over_refused_work(steps)

    assert steps.runs == ["Unit tests"]
    assert landed.result == "merged"
    assert landed.failure is None
    merges = [(e.task_id, e.result) for e in seen.events if isinstance(e, TaskMerged)]
    assert merges == [("waiting", "blocked"), ("1", "merged")]
