import subprocess
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from orbit.agent.domain.containers import BuildSpec
from orbit.agent.domain.runner_networks import name_run_network
from orbit.agent.external.podman_runner import PodmanRunner
from orbit.agent.external.runner_client import RunnerClient
from orbit.execution import ignore_change
from tests.real_podman import TEST_LABEL, PodmanRun, build_env, label_dockerfile, owning_images
from tests.runner_sockets import served

BUILD_WAIT = 600
"""Seconds a test that builds the git image has, at most, to finish."""

GIT_IMAGE = "docker.io/alpine/git:v2.56.1"

GIT_DOCKERFILE = f"FROM {GIT_IMAGE}\n"


@dataclass
class Rig:
    client: RunnerClient
    runner: PodmanRunner
    digest: str


def podman(run: PodmanRun, *arguments: str) -> None:
    command = [*run.podman, *arguments]
    subprocess.run(command, env=build_env(run.home), capture_output=True, check=True, timeout=60)


@asynccontextmanager
async def runner_for(run: PodmanRun, scratch: Path) -> AsyncIterator[Rig]:
    """A runner serving the test Podman, confined to ``scratch``, with an image holding git built
    and the workspace ``w1``'s run network made; every container, network and image it made is
    removed when the block ends."""
    runner_id = f"test{uuid.uuid4().hex}"
    podman_runner = PodmanRunner(run.podman, runner_id, [str(scratch)])
    network = name_run_network(runner_id, "w1")
    context = scratch / "habitat"
    context.mkdir()
    client = RunnerClient(scratch / "r.sock")
    with owning_images(run) as owner:
        (context / "Dockerfile").write_text(label_dockerfile(GIT_DOCKERFILE, owner))
        podman(run, "network", "create", "--internal", network)
        try:
            async with served(scratch / "r.sock", podman_runner):
                spec = BuildSpec(str(context), "Dockerfile", None, {TEST_LABEL: run.run_id})
                yield Rig(client, podman_runner, await client.build(spec, ignore_change))
        finally:
            await podman_runner.remove_leftovers()
            podman(run, "network", "rm", "--force", network)
