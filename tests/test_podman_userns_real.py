"""Mapped containers against a real test Podman with the options user-namespaced containers
need; these run only when asked for, as ``tests/real_podman.py`` says, and not in CI, whose
rootless Podman maps ids differently."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest

from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.external.podman_runner import PodmanRunner, RunnerSettings
from tests.git_repo import git, init_repo
from tests.real_podman import IMAGE, TEST_LABEL, PodmanRun, needs_podman_userns

pytestmark = [pytest.mark.podman, pytest.mark.podman_userns, needs_podman_userns]

WAIT = 20
"""Seconds a command run in a test container has, at most, to finish."""

OWNER_ID = 0
"""The id the tests' own user has as the test Podman sees it: the development stack's
``podman-test`` runs in the tests' user's namespace, its root that user."""


@pytest.fixture
async def runner(test_podman: PodmanRun, scratch_dir: Path) -> AsyncIterator[PodmanRunner]:
    """A runner of its own on the test Podman, binding from ``scratch_dir``, its roots owned by
    :data:`OWNER_ID`, whose containers are removed when the test ends."""
    own = PodmanRunner(
        test_podman.podman, f"test{uuid.uuid4().hex}", [str(scratch_dir)], RunnerSettings(OWNER_ID)
    )
    try:
        yield own
    finally:
        await own.remove_leftovers()


async def run_in(
    runner: PodmanRunner, container_id: str, command: Sequence[str]
) -> tuple[bytes, int | None]:
    """What ``command`` run in ``container_id`` prints, and its exit status."""
    async with runner.exec(container_id, command, "/work", {}) as process:
        output, _ = await asyncio.wait_for(process.communicate(b""), WAIT)
    return output, process.returncode


async def test_a_mapped_containers_files_belong_to_the_tests_user_who_commits_them(
    runner: PodmanRunner, test_podman: PodmanRun, scratch_dir: Path
) -> None:
    repo = init_repo(scratch_dir / "repo")
    spec = ContainerSpec(
        image=IMAGE,
        user="root",
        binds=(BindMount(str(repo), "/work", "writable"),),
        env={},
        network="none",
        memory=None,
        cpus=None,
        labels={TEST_LABEL: test_podman.run_id},
        identity="mapped",
    )
    container_id = (await runner.start(spec)).container_id

    assert await run_in(runner, container_id, ["id", "-u"]) == (b"1000\n", 0)
    write = ["sh", "-c", "echo container > /work/from-container"]
    assert await run_in(runner, container_id, write) == (b"", 0)
    assert (repo / "from-container").stat().st_uid == os.getuid()
    git(repo, "add", "from-container")
    git(repo, "commit", "-q", "-m", "from the container")
    assert git(repo, "log", "--format=%s") == "from the container"
