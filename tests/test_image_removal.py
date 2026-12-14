"""Removing a workspace's images: the contract the runner's client, over the runner serving the
stand-in ``podman`` of ``tests/fake_podman.py``, and the fake build runtime both keep."""

import json
import sys
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest

from orbit.agent.application.ports import HabitatRuntime, RuntimeFailed
from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL
from orbit.agent.external.podman_runner import PodmanRunner
from orbit.agent.external.runner_client import RunnerClient
from tests.habitat_fakes import FAKE_RUNNER_ID, FakeBuildRuntime, FakeImage
from tests.runner_sockets import served

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"

RUNNER_ID = "test-runner"
"""The runner serving the stand-in ``podman``."""

WORKSPACE = "w1"
"""The workspace whose images are removed."""


class Images(Protocol):
    """A habitat runtime holding images the test puts in it."""

    @property
    def runtime(self) -> HabitatRuntime:
        """The runtime removing the images."""
        ...

    @property
    def runner_id(self) -> str:
        """The runner whose label marks the runtime's own images."""
        ...

    def put(
        self,
        image_id: str,
        labels: Mapping[str, str],
        in_use: bool = False,
        parent: str | None = None,
        created: int | None = None,
    ) -> None:
        """Hold the untagged image ``image_id``, labelled ``labels``, used by a container when
        ``in_use``, built on the image ``parent``, if given, and created in the second
        ``created``, if given; each put without one after the last is the newer."""
        ...

    def take_after_listing(self, image_id: str) -> None:
        """Make the image ``image_id`` go, as another removal takes it, once the runtime has
        listed the images it removes."""
        ...

    def held(self) -> set[str]:
        """The ids of the images held."""
        ...

    def fail_removals(self, message: str) -> None:
        """Make every removal fail with ``message``."""
        ...


@dataclass
class StandInImages:
    """Images in the stand-in ``podman``'s store at ``scenario_path``, which the runner
    ``runtime`` reaches through its client."""

    runtime: RunnerClient
    scenario_path: Path
    runner_id: str = RUNNER_ID

    @property
    def _store(self) -> Path:
        """The stand-in's store of images."""
        return Path(f"{self.scenario_path}.images")

    def _read(self) -> list[dict[str, object]]:
        """The images in the stand-in's store, oldest first."""
        return json.loads(self._store.read_text()) if self._store.exists() else []

    def put(
        self,
        image_id: str,
        labels: Mapping[str, str],
        in_use: bool = False,
        parent: str | None = None,
        created: int | None = None,
    ) -> None:
        images = self._read()
        image = {
            "Id": image_id,
            "Labels": dict(labels),
            "Created": len(images) if created is None else created,
            "InUse": in_use,
            "ParentId": parent,
        }
        self._store.write_text(json.dumps([*images, image]))

    def take_after_listing(self, image_id: str) -> None:
        images = [
            {**image, "GoesAfterListing": True} if image["Id"] == image_id else image
            for image in self._read()
        ]
        self._store.write_text(json.dumps(images))

    def held(self) -> set[str]:
        return {str(image["Id"]) for image in self._read()}

    def fail_removals(self, message: str) -> None:
        scenario = json.loads(self.scenario_path.read_text())
        answer = {"exit": 125, "stderr": message}
        self.scenario_path.write_text(json.dumps({**scenario, "rmi": answer}))


@dataclass
class FakeImages:
    """Images the fake build runtime ``runtime`` holds."""

    runtime: FakeBuildRuntime
    runner_id: str = FAKE_RUNNER_ID

    def put(
        self,
        image_id: str,
        labels: Mapping[str, str],
        in_use: bool = False,
        parent: str | None = None,
        created: int | None = None,
    ) -> None:
        # The fake runtime removes only the images it chooses, never the one each is built on.
        self.runtime.images[image_id] = FakeImage(labels, in_use, parent)

    def take_after_listing(self, image_id: str) -> None:
        # The fake runtime lists and removes in one step, so nothing takes an image between.
        pass

    def held(self) -> set[str]:
        return set(self.runtime.images)

    def fail_removals(self, message: str) -> None:
        self.runtime.remove_failure = message


@pytest.fixture(params=["runner", "fake"])
async def images(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[Images]:
    """A runtime holding no images: the runner's client, over the runner serving the stand-in
    ``podman``, and the fake build runtime."""
    if request.param == "fake":
        yield FakeImages(FakeBuildRuntime())
        return
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps({"ps": {"stdout": "[]"}}))
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario_path))
    socket_path = tmp_path / "r.sock"
    async with served(socket_path, PodmanRunner(podman, RUNNER_ID, [])):
        yield StandInImages(RunnerClient(socket_path), scenario_path)


def own(images: Images, workspace_id: str = WORKSPACE) -> dict[str, str]:
    """The labels of an image ``images``' runtime built for the workspace ``workspace_id``."""
    return {RUNNER_LABEL: images.runner_id, WORKSPACE_LABEL: workspace_id}


# The contract


async def test_removing_a_workspaces_images_leaves_only_the_kept_ones(images: Images) -> None:
    images.put("old-habitat", own(images))
    images.put("old-slice", own(images))
    images.put("habitat", own(images))
    images.put("slice", own(images))

    removed = await images.runtime.remove_images(WORKSPACE, {"habitat", "slice"})

    assert removed == {"old-habitat", "old-slice"}
    assert images.held() == {"habitat", "slice"}


async def test_an_image_without_the_runners_label_is_never_removed(images: Images) -> None:
    images.put("foreign", {WORKSPACE_LABEL: WORKSPACE})
    images.put("another-runners", {**own(images), RUNNER_LABEL: "another"})

    removed = await images.runtime.remove_images(WORKSPACE, set())

    assert removed == frozenset()
    assert images.held() == {"foreign", "another-runners"}


async def test_another_workspaces_images_are_never_removed(images: Images) -> None:
    images.put("theirs", own(images, "w2"))
    images.put("mine", own(images))

    removed = await images.runtime.remove_images(WORKSPACE, set())

    assert removed == {"mine"}
    assert images.held() == {"theirs"}


async def test_an_image_a_container_uses_stays(images: Images) -> None:
    images.put("running", own(images), in_use=True)
    images.put("idle", own(images))

    removed = await images.runtime.remove_images(WORKSPACE, set())

    assert removed == {"idle"}
    assert images.held() == {"running"}


async def test_a_removal_that_fails_raises_the_ports_error(images: Images) -> None:
    images.put("old", own(images))
    images.fail_removals("the store is locked")

    with pytest.raises(RuntimeFailed, match="the store is locked"):
        await images.runtime.remove_images(WORKSPACE, set())

    assert images.held() == {"old"}


async def test_removing_an_old_habitat_with_its_slice_removes_and_reports_both(
    images: Images,
) -> None:
    images.put("old-habitat", own(images))
    images.put("old-slice", own(images), parent="old-habitat")
    images.put("habitat", own(images))
    images.put("slice", own(images), parent="habitat")

    removed = await images.runtime.remove_images(WORKSPACE, {"habitat", "slice"})

    assert removed == {"old-habitat", "old-slice"}
    assert images.held() == {"habitat", "slice"}


async def test_removing_a_slice_leaves_the_kept_habitat_it_was_built_on(images: Images) -> None:
    images.put("habitat", own(images))
    images.put("slice", own(images), parent="habitat")

    removed = await images.runtime.remove_images(WORKSPACE, {"habitat"})

    assert removed == {"slice"}
    assert images.held() == {"habitat"}


async def test_keeping_a_slice_leaves_the_habitat_it_was_built_on(images: Images) -> None:
    images.put("habitat", own(images))
    images.put("slice", own(images), parent="habitat")

    removed = await images.runtime.remove_images(WORKSPACE, {"slice"})

    assert removed == frozenset()
    assert images.held() == {"habitat", "slice"}


async def test_keeping_the_last_of_a_chain_leaves_every_image_it_was_built_on(
    images: Images,
) -> None:
    images.put("habitat", own(images))
    images.put("step", own(images), parent="habitat")
    images.put("slice", own(images), parent="step")

    removed = await images.runtime.remove_images(WORKSPACE, {"slice"})

    assert removed == frozenset()
    assert images.held() == {"habitat", "step", "slice"}


async def test_removing_a_slice_with_a_step_of_its_second_removes_and_reports_both(
    images: Images,
) -> None:
    images.put("habitat", own(images), created=0)
    images.put("step", own(images), parent="habitat", created=1)
    images.put("slice", own(images), parent="step", created=1)

    removed = await images.runtime.remove_images(WORKSPACE, {"habitat"})

    assert removed == {"slice", "step"}
    assert images.held() == {"habitat"}


async def test_an_image_gone_before_its_removal_counts_as_removed(images: Images) -> None:
    images.put("taken", own(images))
    images.put("old", own(images))
    images.take_after_listing("taken")

    removed = await images.runtime.remove_images(WORKSPACE, set())

    assert removed == {"taken", "old"}
    assert images.held() == set()
