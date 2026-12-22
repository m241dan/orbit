"""Removing the images a workspace's habitat builds no longer uses: those of the build before
once a rebuild is proven, the rebuild's own once it breaks, never the slice a container uses or
a bootstrap slice, and a removal that fails recorded on the build's span, the build's outcome
standing."""

import asyncio
from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import Event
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


async def publish_nothing(event: Event) -> None:
    """Publish ``event`` to no one."""


async def builder_of(
    runtime: FakeBuildRuntime,
    steps: PlacedSteps,
    telemetry: Telemetry | None = None,
    bootstrap_slices: Collection[str] = (),
) -> HabitatBuilder:
    """A builder for ``w1`` building with ``runtime``, proving with ``steps`` and ``LINT``,
    traced with ``telemetry``, the ``bootstrap_slices`` remembered, its habitat detected."""
    tree = tree_tracking(*TRACKED)
    detection = HabitatDetection(DetectionParts("w1", None, tree, FakeStore(), publish_nothing))
    await detection.detect()
    site = BuilderSite(
        RunSite(runtime),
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
        lambda event: None,
        lambda: datetime(2026, 12, 14, tzinfo=UTC),
        telemetry or NoTelemetry(),
        bootstrap_slices=lambda: bootstrap_slices,
    )
    return HabitatBuilder(parts)


def record_of(builder: HabitatBuilder) -> HabitatRecord:
    record = builder._parts.detection.record
    assert record is not None
    return record


async def build_quietly(builder: HabitatBuilder) -> None:
    """Start a build with ``builder`` and wait for it to end."""
    builder.start("asked")
    await eventually(lambda: builder.activity == "idle", poll=0)


async def rebuilt(runtime: FakeBuildRuntime, builder: HabitatBuilder) -> None:
    """Build with ``builder`` once, then again, the rebuild's images new ones."""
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
