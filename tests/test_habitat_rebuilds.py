"""Rebuilding a habitat as landings change its inputs: a landing that edits an input marks a
proven habitat stale and rebuilds it, keeping the old digests until the rebuild is proven; one
that edits no input, or doesn't move the base, changes nothing; one during a build queues one
more build, never more than one, for the newest landing's reason; each rebuild's span names
just the inputs its landing changed; and a tree or store that fails leaves the landing as it was
and the record unchanged, the failure on the landing's span. The inputs include the project's
configured ones and the setup's watched files, and a workspace host wires it all in only with
habitats on."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import (
    DetectionParts,
    HabitatDetection,
    read_habitat_inputs,
)
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.ports import Merge, StoreFailed, TreeFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import (
    HabitatOrigin,
    HabitatRecord,
    ProvenBuild,
    break_habitat,
    prove,
    start_habitat,
)
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import Event, HabitatChanged, TaskSpec, TurnEndReason
from orbit.tracing import AttributeKey, NoTelemetry, SpanName, Telemetry
from tests.agent_fakes import (
    Call,
    FakeStore,
    beside_for,
    board_of,
    checking,
    claims_done,
    desk_for,
    habitat_building,
    start,
    trace_as,
    until_marked,
)
from tests.habitat_fakes import SLICE_ID, FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_hosts import built, opening, states
from tests.merge_hold_helpers import NO_REVIEW, LandingTree
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

LINT = VerificationStep(name="Lint", command=("ruff", "check"))
TRACKED = ("Dockerfile", "uv.lock", ".python-version", "src/a.py", "tools/x.sh", "setup.sh")
SETUP_SCRIPT = Setup(command=("sh", "setup.sh"), watch=("setup.sh",))
OLD_SLICE = "sha256:old-slice"
PROVEN_AT = datetime(2026, 12, 1, tzinfo=UTC)
ORIGIN = HabitatOrigin("repository", "Dockerfile", None)
OLD_INPUTS = {"Dockerfile": "Dockerfile@0", "uv.lock": "uv.lock@old", ".python-version": "x"}


def commit_number(commit: str) -> int:
    """How many commits ``commit`` is after the base: ``c2`` is 2, the base 0."""
    return int(commit.removeprefix("c")) if commit.startswith("c") else 0


class InputsTree(LandingTree):
    """A tree whose base follows what merges, tracking :data:`TRACKED` at every commit, each
    file's blob id changing only at the commits ``edits`` say edit it: commit -> paths, which
    are the files changed after a commit. It notes each commit it's asked the blob ids of."""

    def __init__(self, edits: Mapping[str, tuple[str, ...]], *merges: Merge) -> None:
        super().__init__(*merges)
        self.edits = edits
        self.asked_tracked: list[str] = []

    async def tracked_files(self, commit: str) -> list[str]:
        self._fail("tracked_files")
        return list(TRACKED)

    async def read_blob_ids(self, commit: str) -> dict[str, str]:
        self.asked_tracked.append(commit)
        self._fail("read_blob_ids")
        return {path: self._blob(commit, path) for path in TRACKED}

    async def changed_files(self, start: str, end: str) -> list[str]:
        self.asked_changed.append((start, end))
        self._fail("changed_files")
        after = range(commit_number(start) + 1, commit_number(end) + 1)
        edited = (self.edits.get(f"c{number}", ()) for number in after)
        return sorted({path for paths in edited for path in paths})

    def _blob(self, commit: str, path: str) -> str:
        """The blob id of ``path`` at ``commit``: named for how often it was edited by then."""
        edited = sum(
            path in paths
            for edit, paths in self.edits.items()
            if commit_number(edit) <= commit_number(commit)
        )
        return f"{path}@{edited}"


class HabitatReadFails(InputsTree):
    """An :class:`InputsTree` whose base, once :attr:`armed`, can't be read the second time
    it's asked: by the habitat's rebuilds before a landing, after the checks' config read
    it."""

    armed = False
    asked = 0

    async def base_commit(self) -> str:
        self.asked += 1 if self.armed else 0
        if self.asked == 2:
            raise TreeFailed("git rev-parse failed")
        return await super().base_commit()


class SavesFailing(FakeStore):
    """A store whose saves of a habitat record fail once :attr:`failing` is set."""

    failing = False

    async def save_habitat(self, record: HabitatRecord) -> None:
        if self.failing:
            raise StoreFailed("disk full")
        await super().save_habitat(record)


class HeldSaves(FakeStore):
    """A store holding each save of a ``building`` record until :attr:`gate` is set, noting
    in :attr:`held` that one waits."""

    def __init__(self, workspace_id: str) -> None:
        super().__init__(workspace_id=workspace_id)
        self.gate = asyncio.Event()
        self.held = False

    async def save_habitat(self, record: HabitatRecord) -> None:
        if record.state == "building":
            self.held = True
            await self.gate.wait()
        await super().save_habitat(record)


class HeldBlobIds(InputsTree):
    """An :class:`InputsTree` holding each read of blob ids, once :attr:`holding` is set, until
    :attr:`gate` is set, noting in :attr:`held` that one waits."""

    def __init__(self, edits: Mapping[str, tuple[str, ...]]) -> None:
        super().__init__(edits)
        self.gate = asyncio.Event()
        self.holding = False
        self.held = False

    async def read_blob_ids(self, commit: str) -> dict[str, str]:
        if self.holding:
            self.held = True
            await self.gate.wait()
        return await super().read_blob_ids(commit)


class SavedRecords(FakeStore):
    """A store noting every habitat record saved, in order, in :attr:`habitats_saved`."""

    def __init__(self, workspace_id: str) -> None:
        super().__init__(workspace_id=workspace_id)
        self.habitats_saved: list[HabitatRecord] = []

    async def save_habitat(self, record: HabitatRecord) -> None:
        self.habitats_saved.append(record)
        await super().save_habitat(record)


class Recording:
    """Publishing that keeps every event."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)


def proven_record() -> HabitatRecord:
    """``w1``'s habitat, proven at the base on :data:`OLD_SLICE`, from its inputs there."""
    record = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
    inputs = {path: f"{path}@0" for path in ("Dockerfile", "uv.lock", ".python-version")}
    build = ProvenBuild("sha256:old", OLD_SLICE, "base", inputs, (LINT,))
    return prove(record, build, PROVEN_AT)


@dataclass
class Rebuilding:
    """A work lane on its ``task_ids``, each claimed done, landing in ``tree``, whose landings
    rebuild the habitat ``detection`` owns with ``builder``, through ``rebuilds``, sliced by
    ``runtime`` and proven by ``steps``, the habitat's changes published to ``seen``."""

    lane: WorkLane
    tasks: Tasks
    task_ids: list[str]
    tree: InputsTree
    detection: HabitatDetection
    builder: HabitatBuilder
    rebuilds: HabitatRebuilds
    runtime: FakeBuildRuntime
    steps: PlacedSteps
    seen: Recording

    async def run(self) -> None:
        """Run the tasks to their end."""
        assert await asyncio.wait_for(self.lane.run(), 5) == "finished"

    async def built(self) -> None:
        """Wait for the builds started to end."""
        await eventually(lambda: self.builder.activity == "idle", poll=0)

    def states(self) -> list[str]:
        return [event.state for event in self.seen.events if isinstance(event, HabitatChanged)]

    @property
    def record(self) -> HabitatRecord:
        record = self.detection.record
        assert record is not None
        return record


async def rebuilding(
    tree: InputsTree, tasks: int = 1, telemetry: Telemetry | None = None, **parts: Any
) -> Rebuilding:
    """A lane on ``tasks`` tasks, landing in ``tree``, as :class:`Rebuilding` says, its habitat
    proven, its tasks traced with ``telemetry``; ``parts`` may give the habitat's ``store``,
    the project's ``[habitat]`` table, ``config``, and the ``scripts`` its coders play, each
    claiming its task done unless given."""
    seen = Recording()
    store = parts.get("store") or FakeStore()
    config = parts.get("config")
    detection = HabitatDetection(DetectionParts("w1", None, tree, store, seen))
    await detection.change(proven_record())
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    site = BuilderSite(
        RunSite(runtime),
        "tools",
        NumberedCheckouts(FakeCheckouts(), "w1"),
        "/mirror",
        tree,
        steps,
        UNCAPPED,
    )
    builder = HabitatBuilder(
        BuilderParts(
            "w1",
            site,
            detection,
            config,
            lambda: (LINT,),
            FakeStore(),
            lambda event: None,
            lambda: PROVEN_AT,
            telemetry if telemetry is not None else NoTelemetry(),
        )
    )
    rebuilds = HabitatRebuilds(RebuildParts(detection, builder, tree, config))
    board = Tasks(TaskBoard(), seen)
    task_ids = [board.board.add(TaskSpec(prompt=f"Task {n}.")) for n in range(tasks)]
    desk = desk_for(
        seen,
        *parts.get("scripts", [claims_done] * tasks),
        tree=tree,
        triggers=NO_REVIEW,
        habitat_record=lambda: detection.record,
    )
    verification = checking((), PlacedSteps())
    verifier = Verifier(verification.verification, lambda: (), board, seen, tree)
    tracing = trace_as(TaskTracing, telemetry)
    lane = WorkLane(
        desk, board, verifier, beside_for(desk, board, tracing=tracing, habitats=rebuilds)
    )
    return Rebuilding(
        lane,
        board,
        task_ids,
        tree,
        detection,
        builder,
        rebuilds,
        runtime,
        steps,
        seen,
    )


def task_span(traced: Traced) -> ReadableSpan:
    [span] = traced.spans("orbit.task")
    return span


def build_reasons(traced: Traced) -> list[object]:
    """The reasons the habitat's builds traced in ``traced`` ran for, in the order they ran."""
    return [
        dict(span.attributes or {})[AttributeKey.HABITAT_BUILD_REASON]
        for span in traced.spans(SpanName.HABITAT_BUILD)
    ]


async def test_a_landing_editing_the_lockfile_marks_the_habitat_stale_and_rebuilds_it() -> None:
    traced = Traced()
    rebuild = await rebuilding(InputsTree({"c1": ("uv.lock",)}), telemetry=traced.telemetry)
    rebuild.steps.gate = asyncio.Event()

    await rebuild.run()
    await eventually(lambda: len(rebuild.steps.runs) == 1, poll=0)

    assert rebuild.states() == ["proven", "stale", "building", "proving"]
    assert rebuild.record.slice_digest == OLD_SLICE
    rebuild.steps.gate.set()
    await rebuild.built()
    assert rebuild.states()[-1] == "proven"
    assert rebuild.record.slice_digest == SLICE_ID
    assert rebuild.record.built_at_commit == "c1"
    assert rebuild.record.inputs["uv.lock"] == "uv.lock@1"
    assert build_reasons(traced) == ["inputs changed: uv.lock"]


async def test_a_landing_editing_no_input_changes_nothing_and_lists_no_tree() -> None:
    rebuild = await rebuilding(InputsTree({"c1": ("src/a.py",)}))

    await rebuild.run()

    assert rebuild.states() == ["proven"]
    assert rebuild.runtime.builds == []
    assert rebuild.builder.activity == "idle"
    assert ("base", "c1") in rebuild.tree.asked_changed
    assert rebuild.tree.asked_tracked == []


async def test_a_broken_habitat_whose_landing_edits_no_input_lists_no_tree() -> None:
    rebuild = await rebuilding(InputsTree({"c1": ("src/a.py",)}))
    await rebuild.detection.change(break_habitat(proven_record(), "it broke"))

    await rebuild.run()

    assert rebuild.tree.asked_tracked == []
    assert rebuild.runtime.builds == []


async def test_changed_files_that_cant_be_listed_mark_nothing_and_list_no_tree() -> None:
    tree = InputsTree({"c1": ("uv.lock",)})
    rebuild = await rebuilding(tree)
    tree.base = "c1"
    tree.failures["changed_files"] = TreeFailed("git diff failed")

    await rebuild.rebuilds.check("base")

    assert tree.asked_tracked == []
    assert rebuild.record == proven_record()
    assert rebuild.runtime.builds == []


async def test_a_landing_during_a_build_queues_one_more_build_run_after_it() -> None:
    rebuild = await rebuilding(InputsTree({"c1": (".python-version",)}))
    rebuild.steps.gate = asyncio.Event()
    rebuild.builder.start("asked")
    await eventually(lambda: len(rebuild.steps.runs) == 1, poll=0)

    await rebuild.run()

    assert len(rebuild.runtime.builds) == 1
    assert "stale" not in rebuild.states()
    rebuild.steps.gate.set()
    await rebuild.built()
    assert len(rebuild.runtime.builds) == 2
    assert rebuild.record.state == "proven"
    assert rebuild.record.built_at_commit == "c1"


async def test_two_landings_during_a_build_queue_one_more_for_the_newest_reason() -> None:
    traced = Traced()
    edits = {"c1": (".python-version",), "c2": ("uv.lock",)}
    rebuild = await rebuilding(InputsTree(edits), tasks=2, telemetry=traced.telemetry)
    rebuild.steps.gate = asyncio.Event()
    rebuild.builder.start("asked")
    await eventually(lambda: len(rebuild.steps.runs) == 1, poll=0)

    await rebuild.run()
    rebuild.steps.gate.set()
    await rebuild.built()

    assert len(rebuild.runtime.builds) == 2
    assert rebuild.record.built_at_commit == "c2"
    assert rebuild.record.inputs[".python-version"] == ".python-version@1"
    assert rebuild.record.inputs["uv.lock"] == "uv.lock@1"
    assert build_reasons(traced) == ["asked", "inputs changed: uv.lock"]


async def test_a_landing_that_merges_nothing_checks_nothing() -> None:
    tree = InputsTree({"c1": ("uv.lock",)}, Merge("blocked", "changes in the way"))
    rebuild = await rebuilding(tree)

    await rebuild.run()

    assert tree.asked_tracked == []
    assert rebuild.states() == ["proven"]
    assert rebuild.runtime.builds == []


async def test_inputs_that_cant_be_listed_leave_the_landing_and_record_it_on_its_span() -> None:
    traced = Traced()
    tree = InputsTree({"c1": ("uv.lock",)})
    tree.failures["read_blob_ids"] = TreeFailed("git ls-tree failed")
    rebuild = await rebuilding(tree, telemetry=traced.telemetry)

    await rebuild.run()

    assert rebuild.tasks.board.get(rebuild.task_ids[0]).status == "completed"
    assert tree.base == "c1"
    assert rebuild.states() == ["proven"]
    assert rebuild.record == proven_record()
    assert rebuild.runtime.builds == []
    span = task_span(traced)
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description == "The habitat's inputs couldn't be checked: git ls-tree failed"


async def test_a_base_that_cant_be_read_before_the_landing_checks_nothing() -> None:
    traced = Traced()
    tree = HabitatReadFails({"c1": ("uv.lock",)})

    async def claims_done_as_the_base_fails(call: Call) -> TurnEndReason:
        tree.armed = True
        return await claims_done(call)

    rebuild = await rebuilding(
        tree, telemetry=traced.telemetry, scripts=[claims_done_as_the_base_fails]
    )

    await rebuild.run()

    assert tree.base == "c1"
    assert tree.asked_tracked == []
    assert rebuild.states() == ["proven"]
    assert task_span(traced).status.description == (
        "The habitat's inputs couldn't be checked: git rev-parse failed"
    )


async def test_a_store_that_cant_mark_the_habitat_stale_starts_no_build() -> None:
    traced = Traced()
    store = SavesFailing(workspace_id="w1")
    rebuild = await rebuilding(
        InputsTree({"c1": ("uv.lock",)}), telemetry=traced.telemetry, store=store
    )
    store.failing = True

    await rebuild.run()

    assert rebuild.record == proven_record()
    assert rebuild.runtime.builds == []
    assert task_span(traced).status.description == (
        "The habitat's inputs couldn't be checked: disk full"
    )


async def test_a_habitat_without_a_dockerfile_isnt_checked_after_a_landing() -> None:
    rebuild = await rebuilding(InputsTree({"c1": ("uv.lock",)}))
    await rebuild.detection.change(replace(proven_record(), dockerfile_path=None))

    await rebuild.run()

    assert rebuild.tree.asked_tracked == []
    assert rebuild.runtime.builds == []


async def test_a_landing_as_a_build_starts_before_its_record_says_so_only_queues() -> None:
    store = HeldSaves(workspace_id="w1")
    rebuild = await rebuilding(InputsTree({"c1": ("uv.lock",)}), store=store)
    rebuild.builder.start("asked")
    await eventually(lambda: store.held, poll=0)
    rebuild.tree.base = "c1"

    await rebuild.rebuilds.check("base")

    assert rebuild.record.state == "proven"
    assert "stale" not in rebuild.states()
    store.gate.set()
    await rebuild.built()
    assert len(rebuild.runtime.builds) == 2
    assert rebuild.record.state == "proven"
    assert rebuild.record.built_at_commit == "c1"


async def test_a_broken_unbuilt_habitat_isnt_rebuilt_by_a_landing_editing_no_input() -> None:
    rebuild = await rebuilding(InputsTree({"c1": ("src/a.py",)}))
    broken = break_habitat(start_habitat("w1", ORIGIN, ()), "Dockerfile: unknown instruction")
    await rebuild.detection.change(broken)

    await rebuild.run()

    assert rebuild.record == broken
    assert rebuild.states() == ["proven", "broken"]
    assert rebuild.runtime.builds == []
    assert rebuild.builder.activity == "idle"


async def test_a_broken_habitat_proven_before_isnt_rebuilt_by_a_landing_editing_no_input() -> None:
    rebuild = await rebuilding(InputsTree({"c1": ("src/a.py",)}))
    broken = break_habitat(replace(proven_record(), inputs=OLD_INPUTS), "uv sync failed")
    await rebuild.detection.change(broken)

    await rebuild.run()

    assert rebuild.record == broken
    assert rebuild.states() == ["proven", "broken"]
    assert rebuild.runtime.builds == []


async def test_a_broken_habitat_is_rebuilt_for_the_inputs_its_landing_changed() -> None:
    traced = Traced()
    rebuild = await rebuilding(InputsTree({"c1": ("uv.lock",)}), telemetry=traced.telemetry)
    broken = break_habitat(replace(proven_record(), inputs=OLD_INPUTS), "uv sync failed")
    await rebuild.detection.change(broken)
    rebuild.steps.gate = asyncio.Event()

    await rebuild.run()
    await eventually(lambda: len(rebuild.steps.runs) == 1, poll=0)

    assert rebuild.states() == ["proven", "broken", "stale", "building", "proving"]
    rebuild.steps.gate.set()
    await rebuild.built()
    assert rebuild.record.state == "proven"
    assert build_reasons(traced) == ["inputs changed: uv.lock"]


async def test_a_landing_editing_only_a_configured_input_marks_the_habitat_stale() -> None:
    config = HabitatConfig(inputs=("tools/x.sh",))
    rebuild = await rebuilding(InputsTree({"c1": ("tools/x.sh",)}), config=config)

    await rebuild.run()
    await rebuild.built()

    assert rebuild.states()[:2] == ["proven", "stale"]
    assert len(rebuild.runtime.builds) == 1


async def test_a_landing_editing_only_the_setup_script_marks_the_habitat_stale() -> None:
    tree = InputsTree({"c1": ("setup.sh",)})
    tree.setup = SETUP_SCRIPT
    rebuild = await rebuilding(tree)

    await rebuild.run()
    await rebuild.built()

    assert rebuild.states()[:2] == ["proven", "stale"]
    assert len(rebuild.runtime.builds) == 1


async def test_a_rebuild_proves_the_very_inputs_the_next_check_reads() -> None:
    config = HabitatConfig(inputs=("tools/x.sh",))
    tree = InputsTree({"c1": ("uv.lock",)})
    tree.setup = SETUP_SCRIPT
    rebuild = await rebuilding(tree, config=config)
    await rebuild.run()
    await rebuild.built()

    await rebuild.rebuilds.check("c0")

    assert rebuild.record.state == "proven"
    assert rebuild.record.inputs == await read_habitat_inputs(tree, "c1", "Dockerfile", config)
    assert set(rebuild.record.inputs) == {*TRACKED} - {"src/a.py"}
    assert len(rebuild.runtime.builds) == 1


async def test_a_record_reproven_while_inputs_are_read_is_the_one_marked_stale() -> None:
    tree = HeldBlobIds({"c1": ("uv.lock",)})
    store = SavedRecords("w1")
    rebuild = await rebuilding(tree, store=store)
    reproven = prove(
        proven_record(),
        ProvenBuild("sha256:new", "sha256:new-slice", "c0", proven_record().inputs, (LINT,)),
        PROVEN_AT,
    )
    tree.base, tree.holding = "c1", True
    checking_inputs = asyncio.ensure_future(rebuild.rebuilds.check("c0"))
    await eventually(lambda: tree.held, poll=0)

    await rebuild.detection.change(reproven)
    tree.gate.set()
    await asyncio.wait_for(checking_inputs, 5)
    await rebuild.built()

    [stale, *_] = [record for record in store.habitats_saved if record.state == "stale"]
    assert (stale.habitat_digest, stale.slice_digest) == ("sha256:new", "sha256:new-slice")
    assert stale.built_at_commit == "c0"


async def test_a_landing_editing_an_unconfigured_script_changes_nothing() -> None:
    rebuild = await rebuilding(InputsTree({"c1": ("tools/x.sh", "setup.sh")}))

    await rebuild.run()

    assert rebuild.states() == ["proven"]
    assert rebuild.runtime.builds == []


async def landed_in_host(
    edits: Mapping[str, tuple[str, ...]], runtime: FakeBuildRuntime, **parts: Any
) -> list[str]:
    """The habitat states a workspace host over a tree with ``edits`` publishes as it opens,
    builds its habitat with ``runtime`` and lands one task, its other ``parts`` given, until
    the builds it started end."""
    tree = InputsTree(edits)
    session, _, _ = opening(
        runtime, PlacedSteps(), scripts=(claims_done,), tree=tree, triggers=NO_REVIEW, **parts
    )
    events = await built(session)
    await start(session, "Edit it.")
    await eventually(lambda: board_of(session).get("1").status == "completed")
    await eventually(lambda: not habitat_building(session), poll=0)
    events += await until_marked(session)
    await session.close()
    return states(events)


async def test_a_host_with_habitats_on_rebuilds_a_habitat_whose_lockfile_a_task_edits() -> None:
    runtime = FakeBuildRuntime()

    seen = await landed_in_host({"c1": ("uv.lock",)}, runtime)

    assert seen[: seen.index("proven") + 2] == ["none", "building", "proving", "proven", "stale"]
    assert seen[-1] == "proven"
    assert len(runtime.builds) == 2


async def test_a_host_checks_landings_against_the_configured_inputs_its_habitat_has() -> None:
    runtime = FakeBuildRuntime()
    config = HabitatConfig(inputs=("tools/x.sh",))

    seen = await landed_in_host({"c1": ("src/a.py",)}, runtime, habitat_config=config)

    assert "stale" not in seen
    assert len(runtime.builds) == 1


async def test_a_host_rebuilds_a_habitat_whose_configured_input_a_task_edits() -> None:
    runtime = FakeBuildRuntime()
    config = HabitatConfig(inputs=("tools/x.sh",))

    seen = await landed_in_host({"c1": ("tools/x.sh",)}, runtime, habitat_config=config)

    assert "stale" in seen
    assert len(runtime.builds) == 2


async def test_a_host_whose_habitat_sets_test_podman_has_its_proofs_and_checks_ask_for_it() -> None:
    runtime = FakeBuildRuntime()
    config = HabitatConfig(test_podman=True)

    await landed_in_host({"c1": ("src/a.py",)}, runtime, habitat_config=config)

    asked = {spec.test_access for _, spec in runtime.started if spec.kind == "check"}
    assert asked == {"test-podman"}


async def test_a_host_whose_habitat_doesnt_set_test_podman_has_no_check_ask_for_it() -> None:
    runtime = FakeBuildRuntime()

    await landed_in_host({"c1": ("src/a.py",)}, runtime, habitat_config=HabitatConfig())

    asked = {spec.test_access for _, spec in runtime.started if spec.kind == "check"}
    assert asked == {"none"}
