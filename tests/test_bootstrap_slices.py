"""The bootstrap slices, each built once and remembered by its bootstrap image."""

import asyncio

import pytest

from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.ports import RuntimeFailed
from orbit.agent.domain.containers import WORKSPACE_LABEL
from tests.habitat_fakes import SLICE_ID, FakeBuildRuntime, SliceAsked

BOOTSTRAP = "localhost/orbit-bootstrap:latest"
TOOLS = "localhost/orbit-tools:latest"
LABELS = {WORKSPACE_LABEL: "w1"}


async def test_the_bootstrap_slice_is_added_from_the_tools_image_onto_the_bootstrap_image() -> None:
    runtime = FakeBuildRuntime()
    assert await BootstrapSlices(runtime, TOOLS, LABELS).find_slice(BOOTSTRAP) == SLICE_ID
    assert runtime.slices == [SliceAsked(BOOTSTRAP, TOOLS, LABELS)]


async def test_an_image_asked_for_again_is_remembered_rather_than_built_again() -> None:
    runtime = FakeBuildRuntime()
    slices = BootstrapSlices(runtime, TOOLS, LABELS)
    await slices.find_slice(BOOTSTRAP)
    assert await slices.find_slice(BOOTSTRAP) == SLICE_ID
    assert len(runtime.slices) == 1


async def test_an_image_asked_for_twice_at_once_is_built_once() -> None:
    runtime = FakeBuildRuntime()
    slices = BootstrapSlices(runtime, TOOLS, LABELS)
    found = await asyncio.gather(slices.find_slice(BOOTSTRAP), slices.find_slice(BOOTSTRAP))
    assert (list(found), len(runtime.slices)) == ([SLICE_ID, SLICE_ID], 1)


async def test_each_bootstrap_image_gets_a_slice_of_its_own() -> None:
    runtime = FakeBuildRuntime()
    slices = BootstrapSlices(runtime, TOOLS, LABELS)
    await slices.find_slice(BOOTSTRAP)
    await slices.find_slice("example.com/bootstrap:2")
    assert [asked.habitat_image for asked in runtime.slices] == [
        BOOTSTRAP,
        "example.com/bootstrap:2",
    ]


async def test_a_failed_build_is_raised_and_built_again_when_next_asked_for() -> None:
    runtime = FakeBuildRuntime(slice_failure="no space left")
    slices = BootstrapSlices(runtime, TOOLS, LABELS)
    with pytest.raises(RuntimeFailed, match="no space left"):
        await slices.find_slice(BOOTSTRAP)
    runtime.slice_failure = None
    assert await slices.find_slice(BOOTSTRAP) == SLICE_ID
    assert len(runtime.slices) == 2
