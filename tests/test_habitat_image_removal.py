import asyncio
from collections.abc import Awaitable, Callable, Collection
from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.habitat_builder import (
    BuilderParts,
    BuilderSite,
    HabitatBuilder,
    find_no_recipe_digests,
)
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.ports import ReadFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.verification import StepFailed
from orbit.execution import ignore_awaited, ignore_change
from orbit.tracing import NoTelemetry, SpanEventName, SpanName, Telemetry
from tests.agent_fakes import FakeStore
from tests.habitat_fakes import (
    FAKE_RUNNER_ID,
    HABITAT_ID,
    SLICE_ID,
    FakeBuildRuntime,
    FakeCheckouts,
    FakeImage,
    PlacedSteps,
)
from tests.habitat_hosts import LINT, MIRROR, TRACKED, tree_tracking
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

REBUILT_HABITAT = "sha256:habitat-2"
REBUILT_SLICE = "sha256:slice-2"
BOOTSTRAP_SLICE = "sha256:bootstrap-slice"


async def builder_of(
    runtime: FakeBuildRuntime,
    steps: PlacedSteps,
    telemetry: Telemetry | None = None,
    bootstrap_slices: Collection[str] = (),
    recipe_digests: Callable[[], Awaitable[Collection[str]]] = find_no_recipe_digests,
) -> HabitatBuilder:
    tree = tree_tracking(*TRACKED)
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), ignore_awaited))
    await detection.detect()
    site = BuilderSite(
        RunSite(runtime, addresses=RunAddresses()),
        "tools",
        NumberedCheckouts(FakeCheckouts(), "w1"),
        MIRROR,
        tree,
        steps,
        UNCAPPED,
    )
    parts = BuilderParts(
        "w1",
        site,
        detection,
        None,
        lambda: (LINT,),
        FakeStore(),
        ignore_change,
        lambda: datetime(2026, 12, 14, tzinfo=UTC),
        telemetry or NoTelemetry(),
        bootstrap_slices=lambda: bootstrap_slices,
        recipe_digests=recipe_digests,
    )
    return HabitatBuilder(parts)


def record_of(builder: HabitatBuilder) -> HabitatRecord:
    record = builder._parts.detection.record
    assert record is not None
    return record


async def build_quietly(builder: HabitatBuilder) -> None:
    builder.start("asked")
    await eventually(lambda: builder.activity == "idle", poll=0)


async def rebuilt(runtime: FakeBuildRuntime, builder: HabitatBuilder) -> None:
    await build_quietly(builder)
    runtime.habitat_id, runtime.slice_id = REBUILT_HABITAT, REBUILT_SLICE
    await build_quietly(builder)


async def test_a_proven_rebuild_removes_the_images_of_the_build_before() -> None:
    runtime = FakeBuildRuntime()
    builder = await builder_of(runtime, PlacedSteps())

    await rebuilt(runtime, builder)

    assert set(runtime.images) == {REBUILT_HABITAT, REBUILT_SLICE}
    assert record_of(builder).slice_digest == REBUILT_SLICE


async def test_a_proven_rebuild_keeps_the_slice_before_while_a_container_uses_it() -> None:
    runtime = FakeBuildRuntime()
    builder = await builder_of(runtime, PlacedSteps())
    await build_quietly(builder)
    runtime.images[SLICE_ID] = replace(runtime.images[SLICE_ID], in_use=True)
    runtime.habitat_id, runtime.slice_id = REBUILT_HABITAT, REBUILT_SLICE

    await build_quietly(builder)

    assert SLICE_ID in runtime.images
    assert {REBUILT_HABITAT, REBUILT_SLICE} <= set(runtime.images)


async def test_a_broken_rebuild_removes_its_own_images_keeping_the_proven_ones() -> None:
    runtime, steps = FakeBuildRuntime(), PlacedSteps()
    builder = await builder_of(runtime, steps)
    await build_quietly(builder)
    steps.outcomes[LINT.name] = StepFailed("1 failed")
    runtime.habitat_id, runtime.slice_id = REBUILT_HABITAT, REBUILT_SLICE

    await build_quietly(builder)

    assert record_of(builder).state == "broken"
    assert set(runtime.images) == {HABITAT_ID, SLICE_ID}


async def test_a_build_keeps_the_bootstrap_slices() -> None:
    runtime = FakeBuildRuntime()
    labels = {RUNNER_LABEL: FAKE_RUNNER_ID, WORKSPACE_LABEL: "w1"}
    runtime.images[BOOTSTRAP_SLICE] = FakeImage(labels)
    builder = await builder_of(runtime, PlacedSteps(), bootstrap_slices=(BOOTSTRAP_SLICE,))

    await rebuilt(runtime, builder)

    assert set(runtime.images) == {BOOTSTRAP_SLICE, REBUILT_HABITAT, REBUILT_SLICE}


async def test_a_removal_that_fails_leaves_the_build_proven_and_is_traced() -> None:
    traced = Traced()
    runtime = FakeBuildRuntime(remove_failure="podman: image is locked")
    builder = await builder_of(runtime, PlacedSteps(), traced.telemetry)

    await build_quietly(builder)

    record = record_of(builder)
    assert (record.state, record.habitat_digest, record.slice_digest) == (
        "proven",
        HABITAT_ID,
        SLICE_ID,
    )
    [span] = traced.spans(SpanName.HABITAT_BUILD)
    assert [
        (event.attributes or {}).get("error")
        for event in span.events
        if event.name == SpanEventName.HABITAT_CLEANUP_FAILED
    ] == ["podman: image is locked"]


async def test_removing_superseded_images_while_a_build_runs_leaves_them_to_its_end() -> None:
    runtime = FakeBuildRuntime()
    builder = await builder_of(runtime, PlacedSteps())
    await build_quietly(builder)
    runtime.habitat_id, runtime.slice_id = REBUILT_HABITAT, REBUILT_SLICE
    runtime.slice_gate = gate = asyncio.Event()
    builder.start("asked")
    await eventually(lambda: len(runtime.slices) == 2, poll=0)

    await builder.remove_superseded()

    assert REBUILT_HABITAT in runtime.images
    gate.set()
    await eventually(lambda: builder.activity == "idle", poll=0)
    assert set(runtime.images) == {REBUILT_HABITAT, REBUILT_SLICE}


RECIPE_HABITAT = "sha256:recipe-habitat"
RECIPE_SLICE = "sha256:recipe-slice"


def with_recipe_images(runtime: FakeBuildRuntime) -> None:
    labels = {RUNNER_LABEL: FAKE_RUNNER_ID, WORKSPACE_LABEL: "w1"}
    runtime.images[RECIPE_HABITAT] = FakeImage(labels)
    runtime.images[RECIPE_SLICE] = FakeImage(labels, parent=RECIPE_HABITAT)


async def test_a_build_keeps_the_images_proven_for_tasks_recipes() -> None:
    runtime = FakeBuildRuntime()
    with_recipe_images(runtime)

    async def recipe_digests() -> frozenset[str]:
        return frozenset({RECIPE_HABITAT, RECIPE_SLICE})

    builder = await builder_of(runtime, PlacedSteps(), recipe_digests=recipe_digests)

    await rebuilt(runtime, builder)

    assert set(runtime.images) == {RECIPE_HABITAT, RECIPE_SLICE, REBUILT_HABITAT, REBUILT_SLICE}


async def test_a_removal_while_the_recipes_images_cant_be_read_removes_nothing_and_is_traced() -> (
    None
):
    traced = Traced()
    runtime = FakeBuildRuntime()
    with_recipe_images(runtime)

    async def recipe_digests() -> frozenset[str]:
        raise ReadFailed("database locked")

    builder = await builder_of(
        runtime, PlacedSteps(), traced.telemetry, recipe_digests=recipe_digests
    )

    await build_quietly(builder)

    assert {RECIPE_HABITAT, RECIPE_SLICE, HABITAT_ID, SLICE_ID} <= set(runtime.images)
    [span] = traced.spans(SpanName.HABITAT_BUILD)
    assert [
        (event.attributes or {}).get("error")
        for event in span.events
        if event.name == SpanEventName.HABITAT_CLEANUP_FAILED
    ] == ["database locked"]
