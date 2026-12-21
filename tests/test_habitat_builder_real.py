"""Building, slicing and proving a habitat end to end through ``orbit runner`` and a real test
Podman, its mirror and checkouts in a state directory under the scratch; these run only when
asked for, as ``tests/real_podman.py`` says."""

import subprocess
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.habitat_builder import (
    BuilderParts,
    BuilderSite,
    HabitatBuilder,
)
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.containers import BuildSpec
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.runner_networks import name_run_network
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.checks import build_step_runner
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import GitCoderTree
from orbit.agent.external.podman_runner import PodmanRunner
from orbit.agent.external.runner_client import RunnerClient
from orbit.protocol import Event
from tests.agent_fakes import FakeStore
from tests.git_repo import commit_file, init_repo
from tests.real_podman import (
    IMAGE,
    TEST_LABEL,
    PodmanRun,
    build_env,
    needs_podman,
    remove_images,
)
from tests.runner_sockets import served
from tests.waiting import eventually

pytestmark = [pytest.mark.podman, needs_podman]

READS_SETUP = VerificationStep("Reads setup", ("sh", "-c", "grep -q ready made.txt"))
MISSING = VerificationStep("Missing program", ("sh", "-c", "orbit-not-installed --version"))


@dataclass
class Rig:
    """What a real build uses: the ``client`` reaching the runner, the ``store`` its record is
    saved in, and the ids of the images built, ``images``, to remove afterwards."""

    client: RunnerClient
    store: FakeStore
    images: list[str]


async def publish_nothing(event: Event) -> None:
    """Publish ``event`` to no one."""


def write_repository(root: Path) -> Path:
    """A repository at ``root`` with a Dockerfile from :data:`IMAGE`."""
    init_repo(root)
    commit_file(root, "Dockerfile", f"FROM {IMAGE}\nRUN touch /built\n", "Add the habitat")
    return root


def podman(run: PodmanRun, *arguments: str) -> None:
    """Run the test Podman with ``arguments``, which must succeed."""
    command = [*run.podman, *arguments]
    subprocess.run(command, env=build_env(run.home), capture_output=True, check=True, timeout=60)


@asynccontextmanager
async def runner_for(run: PodmanRun, scratch: Path) -> AsyncIterator[Rig]:
    """A runner serving the test Podman, confined to ``scratch``, with a tools image built,
    and the workspace's run network, which a proof's containers join, made; every container,
    network and image it made removed when the block ends."""
    runner_id = f"test{uuid.uuid4().hex}"
    podman_runner = PodmanRunner(run.podman, runner_id, [str(scratch)])
    network = name_run_network(runner_id, "w1")
    podman(run, "network", "create", "--internal", network)
    socket_path = scratch / "r.sock"
    tools = scratch / "tools"
    tools.mkdir()
    (tools / "Dockerfile").write_text("FROM scratch\nCOPY hello /opt/orbit-tools/bin/hello\n")
    (tools / "hello").write_text("#!/bin/sh\necho hello\n")
    rig = Rig(RunnerClient(socket_path), FakeStore(workspace_id="w1"), [])
    try:
        async with served(socket_path, podman_runner):
            spec = BuildSpec(str(tools), "Dockerfile", None, {TEST_LABEL: run.run_id})
            rig.images.append(await rig.client.build(spec, lambda line: None))
            yield rig
    finally:
        await podman_runner.remove_leftovers()
        podman(run, "network", "rm", "--force", network)
        remove_images(run, rig.images)


async def build_in(
    rig: Rig, scratch: Path, repository: Path, checks: tuple[VerificationStep, ...]
) -> HabitatRecord:
    """The record of ``repository``'s habitat once built, sliced and proven by ``checks``
    after a setup writing ``made.txt``, through ``rig``, in a state directory in ``scratch``."""
    state = scratch / "state"
    mirror = GitMirror(state, "w1", str(repository))
    checkouts = GitCheckouts(state, lambda _: mirror)
    main = GitCoderTree(str(repository), Setup(command=("sh", "-c", "echo ready > made.txt")))
    tree = CheckoutCoderTree(main, mirror, checkouts, "w1")
    detection = HabitatDetection(DetectionParts("w1", None, tree, rig.store, publish_nothing))
    await detection.detect()
    run_step = build_step_runner(ContainerSpawner(rig.client))
    site = BuilderSite(
        RunSite(rig.client),
        rig.images[0],
        NumberedCheckouts(checkouts, "w1"),
        str(mirror.path),
        tree,
        run_step,
        UNCAPPED,
    )
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)  # noqa: E731
    parts = BuilderParts(
        "w1", site, detection, None, lambda: checks, rig.store, lambda event: None, clock
    )
    builder = HabitatBuilder(parts)
    builder.start("test")
    await eventually(lambda: builder.activity == "idle", timeout=600, poll=0.1)
    record = detection.record
    assert record is not None
    rig.images += [digest for digest in (record.habitat_digest, record.slice_digest) if digest]
    return record


async def test_a_repositorys_checks_passing_in_its_habitat_prove_it(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    repository = write_repository(scratch_dir / "repo")
    async with runner_for(test_podman, scratch_dir) as rig:
        record = await build_in(rig, scratch_dir, repository, (READS_SETUP,))

    assert (record.state, record.last_failure) == ("proven", None)
    assert record.inputs.keys() == {"Dockerfile"}
    assert not any((scratch_dir / "state" / "checkouts" / "w1").iterdir())


async def test_a_check_calling_a_program_the_habitat_lacks_breaks_it(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    repository = write_repository(scratch_dir / "repo")
    async with runner_for(test_podman, scratch_dir) as rig:
        record = await build_in(rig, scratch_dir, repository, (READS_SETUP, MISSING))

    assert record.state == "broken"
    assert record.last_failure is not None
    assert record.last_failure.startswith("Missing program failed:")
    assert "not found" in record.last_failure
