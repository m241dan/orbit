import subprocess
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from orbit.agent.application.container_steps import AddedVariables, ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.containers import BuildSpec
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.runner_networks import name_run_network
from orbit.agent.domain.step_images import DigestSteps
from orbit.agent.domain.verification import StepPassed, VerificationStep
from orbit.agent.external.checks import build_step_runner
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.podman_runner import PodmanRunner
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.workspace import write_workspace_tree
from orbit.execution import ignore_change
from tests.git_repo import commit_file, init_repo
from tests.real_podman import (
    TEST_LABEL,
    PodmanRun,
    build_env,
    needs_podman,
    remove_images,
)
from tests.runner_sockets import served

BUILD_WAIT = 600

pytestmark = [pytest.mark.podman, needs_podman, pytest.mark.timeout(BUILD_WAIT)]

GIT_IMAGE = "docker.io/alpine/git:v2.56.1"

GIT_DOCKERFILE = f"FROM {GIT_IMAGE}\n"

LISTS_CHANGES = VerificationStep(
    "Lists changes", ("sh", "-c", 'git diff --name-only "$ORBIT_CHANGED_SINCE"'), narrows=True
)


def find_no_record() -> HabitatRecord | None:
    return None


@dataclass
class Rig:
    client: RunnerClient
    digest: str


def podman(run: PodmanRun, *arguments: str) -> None:
    command = [*run.podman, *arguments]
    subprocess.run(command, env=build_env(run.home), capture_output=True, check=True, timeout=60)


@asynccontextmanager
async def runner_for(run: PodmanRun, scratch: Path) -> AsyncIterator[Rig]:
    """A runner serving the test Podman, confined to ``scratch``, with an image holding git built
    and the workspace's run network made; every container, network and image it made is removed
    when the block ends."""
    runner_id = f"test{uuid.uuid4().hex}"
    podman_runner = PodmanRunner(run.podman, runner_id, [str(scratch)])
    network = name_run_network(runner_id, "w1")
    podman(run, "network", "create", "--internal", network)
    context = scratch / "habitat"
    context.mkdir()
    (context / "Dockerfile").write_text(GIT_DOCKERFILE)
    client = RunnerClient(scratch / "r.sock")
    images: list[str] = []
    try:
        async with served(scratch / "r.sock", podman_runner):
            spec = BuildSpec(str(context), "Dockerfile", None, {TEST_LABEL: run.run_id})
            images.append(await client.build(spec, ignore_change))
            yield Rig(client, images[0])
    finally:
        await podman_runner.remove_leftovers()
        podman(run, "network", "rm", "--force", network)
        remove_images(run, images)


async def test_a_step_reads_what_changed_since_a_tree_written_in_its_checkout(
    test_podman: PodmanRun, scratch_dir: Path
) -> None:
    repository = init_repo(scratch_dir / "repo")
    commit_file(repository, "a.txt", "one\n", "Add a")
    commit_file(repository, "b.txt", "one\n", "Add b")
    state = scratch_dir / "state"
    mirror = GitMirror(state, "w1", str(repository))
    checkouts = GitCheckouts(state, lambda _: mirror)
    checkout = await checkouts.make("w1", "main", "coder")
    start = await write_workspace_tree(checkout)
    assert isinstance(start, str)
    (Path(checkout) / "b.txt").write_text("two\n")

    async with runner_for(test_podman, scratch_dir) as rig:
        site = ContainerSite(
            RunSite(rig.client, addresses=RunAddresses()),
            "w1",
            str(mirror.path),
            find_no_record,
            checkouts,
        )
        run_step = build_step_runner(ContainerSpawner(rig.client))
        runner = StepImages(site).make_runner(
            run_step, DigestSteps(rig.digest), added=AddedVariables(changed_since=start)
        )
        outcome = await runner(LISTS_CHANGES, checkout)

    assert isinstance(outcome, StepPassed), outcome
    assert outcome.output.split() == ["b.txt"]
