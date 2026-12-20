"""The test Podman the real-Podman tests reach, and how they reach it: never through plain
``CONTAINER_HOST``, with a ``HOME`` and ``XDG_RUNTIME_DIR`` of their own, binding only under
``$ORBIT_TEST_SCRATCH`` and labelling what they start ``orbit.test=<run id>``."""

import json
import os
import shutil
import subprocess
import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.inherited_env import (
    PODMAN_DROPPED_VARIABLES,
    InheritedVariables,
    inherit_variables,
)

IMAGE = "docker.io/library/debian:bookworm-slim"
"""The image every real-Podman test starts its containers from."""

TEST_LABEL = "orbit.test"
"""The label on every container a real-Podman test starts, its value the test run's id."""

CRASHED_RUN_AGE = timedelta(hours=6)
"""How long ago another run's container must have been created before pruning takes it for a
crashed run's: comfortably longer than any test run, so runs sharing a test Podman never remove
each other's live containers."""


def is_enabled(env: Mapping[str, str]) -> bool:
    """Whether ``env`` asks for the real-Podman tests and gives them a test Podman and a
    scratch directory."""
    return (
        env.get("ORBIT_PODMAN_TESTS") == "1"
        and bool(env.get("ORBIT_TEST_CONTAINER_HOST"))
        and bool(env.get("ORBIT_TEST_SCRATCH"))
    )


ENABLED = is_enabled(os.environ)
"""Whether the real-Podman tests run: only when asked for, with a test Podman and a scratch
directory given."""

needs_podman = pytest.mark.skipif(
    not ENABLED,
    reason="set ORBIT_PODMAN_TESTS=1, ORBIT_TEST_CONTAINER_HOST and ORBIT_TEST_SCRATCH to run",
)
"""Skips a real-Podman test unless the real-Podman tests run."""


def is_userns_enabled(env: Mapping[str, str]) -> bool:
    """Whether ``env`` asks for the real-Podman tests that start user-namespaced containers
    as well as for the real-Podman tests: the test Podman must have the options those need."""
    return is_enabled(env) and env.get("ORBIT_PODMAN_USERNS_TESTS") == "1"


needs_podman_userns = pytest.mark.skipif(
    not is_userns_enabled(os.environ),
    reason="set ORBIT_PODMAN_USERNS_TESTS=1 as well as ORBIT_PODMAN_TESTS=1,"
    " ORBIT_TEST_CONTAINER_HOST and ORBIT_TEST_SCRATCH to run",
)
"""Skips a real-Podman test that starts user-namespaced containers unless those tests are asked
for, once the test Podman has their options, as well as the real-Podman tests."""

UPSTREAM_VARIABLE = "ORBIT_TEST_UPSTREAM_HOST"
"""The variable naming the host the test Podman's containers reach the tests' process by."""


def find_upstream_host(env: Mapping[str, str]) -> str | None:
    """The host ``env`` says the test Podman's containers reach the tests' process by; none
    where they can't, as from a habitat's check container."""
    return env.get(UPSTREAM_VARIABLE) or None


needs_upstream = pytest.mark.skipif(
    find_upstream_host(os.environ) is None,
    reason=f"set {UPSTREAM_VARIABLE} to the host the test Podman's containers reach the tests by",
)
"""Skips a real-Podman test whose containers call back to the tests' process unless they can."""


@dataclass(frozen=True)
class PodmanRun:
    """The test Podman one test run reaches with the command ``podman``, labelling what it
    starts with ``run_id``, binding only under ``scratch``, with ``home`` as its ``HOME`` and
    ``XDG_RUNTIME_DIR``."""

    podman: tuple[str, ...]
    run_id: str
    scratch: Path
    home: Path


def choose_client(host: str) -> tuple[str, ...]:
    """The Podman command reaching the test Podman at ``host``: ``podman-remote`` where it's
    installed, else ``podman --remote``."""
    if shutil.which("podman-remote"):
        return ("podman-remote", "--url", host)
    return ("podman", "--remote", "--url", host)


def build_env(home: Path) -> dict[str, str]:
    """This process's environment with ``home`` as ``HOME`` and ``XDG_RUNTIME_DIR``, and
    without the variables Podman never gets."""
    inherited = inherit_variables(
        os.environ, InheritedVariables.EVERY_VARIABLE, PODMAN_DROPPED_VARIABLES
    )
    return {**inherited, "HOME": str(home), "XDG_RUNTIME_DIR": str(home)}


def choose_crashed(
    containers: Sequence[Mapping[str, Any]], run_id: str, now: datetime
) -> list[str]:
    """The ids of the containers in ``containers``, ``podman ps`` JSON, that another run than
    ``run_id`` labelled ``orbit.test`` more than ``CRASHED_RUN_AGE`` before ``now``."""
    cutoff = now - CRASHED_RUN_AGE
    return [
        container["Id"]
        for container in containers
        if (label := (container.get("Labels") or {}).get(TEST_LABEL)) is not None
        and label != run_id
        and datetime.fromtimestamp(container["Created"], UTC) < cutoff
    ]


def prune_crashed_runs(run: PodmanRun) -> None:
    """Remove the containers labelled ``orbit.test`` that crashed runs left behind: another
    run's, created more than ``CRASHED_RUN_AGE`` ago."""
    env = build_env(run.home)
    listing = subprocess.run(
        [*run.podman, "ps", "--all", "--format", "json", "--filter", f"label={TEST_LABEL}"],
        env=env,
        capture_output=True,
        check=True,
        timeout=30,
    )
    left = choose_crashed(json.loads(listing.stdout), run.run_id, datetime.now(UTC))
    if left:
        subprocess.run([*run.podman, "rm", "--force", *left], env=env, check=True, timeout=30)


def remove_images(run: PodmanRun, image_ids: Sequence[str]) -> None:
    """Remove the images ``image_ids`` from the test Podman, the newest, last, first, so each
    goes before the images it was built on; one already gone is passed over."""
    env = build_env(run.home)
    for image_id in reversed(image_ids):
        subprocess.run(
            [*run.podman, "image", "rm", "--force", "--ignore", image_id],
            env=env,
            capture_output=True,
            check=True,
            timeout=60,
        )


@pytest.fixture(scope="session")
def podman_run(tmp_path_factory: pytest.TempPathFactory, testrun_uid: str) -> PodmanRun:
    """The test Podman this run reaches, having pruned what crashed runs left; the first
    real-Podman test of each worker asks for it."""
    if not ENABLED:
        pytest.skip("the real-Podman tests aren't asked for")
    run = PodmanRun(
        podman=choose_client(os.environ["ORBIT_TEST_CONTAINER_HOST"]),
        run_id=testrun_uid,
        scratch=Path(os.environ["ORBIT_TEST_SCRATCH"]),
        home=tmp_path_factory.mktemp("podman-home"),
    )
    prune_crashed_runs(run)
    return run


@pytest.fixture
def test_podman(podman_run: PodmanRun, monkeypatch: pytest.MonkeyPatch) -> PodmanRun:
    """The test Podman, with its ``HOME`` and ``XDG_RUNTIME_DIR`` set for this test."""
    monkeypatch.setenv("HOME", str(podman_run.home))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(podman_run.home))
    return podman_run


@pytest.fixture
def scratch_dir(test_podman: PodmanRun) -> Iterator[Path]:
    """A directory of this test's own under the scratch the test Podman shares, removed with
    what's in it when the test ends."""
    directory = test_podman.scratch / f"{test_podman.run_id}-{uuid.uuid4().hex}"
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)
