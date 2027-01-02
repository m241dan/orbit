"""The test Podman the real-Podman tests reach, and how they reach it: never through plain
``CONTAINER_HOST``, with a ``HOME`` and ``XDG_RUNTIME_DIR`` of their own, binding only under
``$ORBIT_TEST_SCRATCH``, labelling what they start ``orbit.test=<run id>``, removing the images
they build, failed builds' steps included, and the containers they start with their anonymous
volumes, and warning of the volumes a run leaves."""

import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.inherited_env import (
    PODMAN_DROPPED_VARIABLES,
    InheritedVariables,
    inherit_variables,
)
from orbit.agent.domain.runner_rules import OwnedKind, build_remove_arguments

IMAGE = "docker.io/library/debian:bookworm-slim"

TEST_LABEL = "orbit.test"
"""The label on every container a real-Podman test starts and every image it builds, its value the
test run's id."""

BUILD_LABEL = "orbit.test.build"
"""The label on each step of every image a real-Podman test builds, its value the building test's
own, so the test removes what its builds left and nothing another test is building on. Podman puts
a build's ``--label`` on its last image alone, so :func:`label_dockerfile` writes both labels into
the Dockerfile."""

CRASHED_RUN_AGE = timedelta(hours=6)
"""How long ago another run's container must have been created before pruning takes it for a
crashed run's: comfortably longer than any test run, so runs sharing a test Podman never remove
each other's live containers. Another run's images go by the same age."""

LEFT_IMAGE_PASSES = 32
"""How many times removing a run's leftover images lists and removes the dangling ones, each pass
leaving their parents dangling for the next: more than any test build has steps."""

IMAGE_LISTING_ATTEMPTS = 3
"""How many times listing the test images is tried: Podman fails a listing, exit status 125, when
another worker removes an image while it reads it, and the next listing no longer sees that
image."""

RUN_OUTPUT = "orbit_podman_run_id"
"""The key under which a worker that used the test Podman tells the controller its run's id."""

USED_RUN = pytest.StashKey[str]()
"""The id of the run that used the test Podman in this session, which its end removes the images
of."""

VOLUMES_BEFORE = pytest.StashKey[frozenset[str]]()
"""The names of the test Podman's volumes as the session started."""

LEFT_VOLUMES = pytest.StashKey[list[str]]()
"""The names of the volumes no container uses that the test Podman gained during the session."""

UNUSED_VOLUMES = ("--filter", "dangling=true")


class WhoseImages(Enum):
    CRASHED_RUNS = "crashed runs'"
    THIS_AND_CRASHED_RUNS = "this run's and crashed runs'"


@dataclass(frozen=True)
class ImageOwner:
    run_id: str
    build_id: str


def is_enabled(env: Mapping[str, str]) -> bool:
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


def is_userns_enabled(env: Mapping[str, str]) -> bool:
    return is_enabled(env) and env.get("ORBIT_PODMAN_USERNS_TESTS") == "1"


needs_podman_userns = pytest.mark.skipif(
    not is_userns_enabled(os.environ),
    reason="set ORBIT_PODMAN_USERNS_TESTS=1 as well as ORBIT_PODMAN_TESTS=1,"
    " ORBIT_TEST_CONTAINER_HOST and ORBIT_TEST_SCRATCH to run",
)

UPSTREAM_VARIABLE = "ORBIT_TEST_UPSTREAM_HOST"


def find_upstream_host(env: Mapping[str, str]) -> str | None:
    return env.get(UPSTREAM_VARIABLE) or None


needs_upstream = pytest.mark.skipif(
    find_upstream_host(os.environ) is None,
    reason=f"set {UPSTREAM_VARIABLE} to the host the test Podman's containers reach the tests by",
)


@dataclass(frozen=True)
class PodmanRun:
    podman: tuple[str, ...]
    run_id: str
    scratch: Path
    home: Path


def choose_client(host: str) -> tuple[str, ...]:
    if shutil.which("podman-remote"):
        return ("podman-remote", "--url", host)
    return ("podman", "--remote", "--url", host)


def build_env(home: Path) -> dict[str, str]:
    inherited = inherit_variables(
        os.environ, InheritedVariables.EVERY_VARIABLE, PODMAN_DROPPED_VARIABLES
    )
    return {**inherited, "HOME": str(home), "XDG_RUNTIME_DIR": str(home)}


def is_crashed(listed: Mapping[str, Any], run_id: str, now: datetime) -> bool:
    label = (listed.get("Labels") or {}).get(TEST_LABEL)
    return (
        label is not None
        and label != run_id
        and datetime.fromtimestamp(listed["Created"], UTC) < now - CRASHED_RUN_AGE
    )


def choose_crashed(
    containers: Sequence[Mapping[str, Any]], run_id: str, now: datetime
) -> list[str]:
    return [container["Id"] for container in containers if is_crashed(container, run_id, now)]


def is_left_unused(image: Mapping[str, Any]) -> bool:
    return (
        bool(image.get("Dangling"))
        and not image.get("Names")
        and not image.get("RepoTags")
        and not image.get("Containers")
    )


def is_runs_own(image: Mapping[str, Any], run_id: str, whose: WhoseImages) -> bool:
    return (
        whose is WhoseImages.THIS_AND_CRASHED_RUNS
        and (image.get("Labels") or {}).get(TEST_LABEL) == run_id
    )


def choose_left_images(
    images: Sequence[Mapping[str, Any]], run_id: str, now: datetime, whose: WhoseImages
) -> list[str]:
    return [
        image["Id"]
        for image in images
        if is_left_unused(image)
        and (is_runs_own(image, run_id, whose) or is_crashed(image, run_id, now))
    ]


def list_test_images(
    run: PodmanRun, selector: str, attempts: int = IMAGE_LISTING_ATTEMPTS
) -> list[dict[str, Any]]:
    """List the images carrying the label ``selector``, a key or a ``key=value``. Raises
    :class:`subprocess.CalledProcessError`, noting Podman's stderr, when each of ``attempts``
    listings fails."""
    listing = subprocess.run(
        [*run.podman, "images", "--all", "--format", "json", "--filter", f"label={selector}"],
        env=build_env(run.home),
        capture_output=True,
        check=False,
        timeout=60,
    )
    if listing.returncode == 0:
        images: list[dict[str, Any]] = json.loads(listing.stdout)
        return images
    if attempts > 1:
        return list_test_images(run, selector, attempts - 1)
    failed = subprocess.CalledProcessError(
        listing.returncode, listing.args, listing.stdout, listing.stderr
    )
    failed.add_note(listing.stderr.decode(errors="replace"))
    raise failed


def remove_chosen_images(
    run: PodmanRun, selector: str, choose: Callable[[Sequence[Mapping[str, Any]]], list[str]]
) -> None:
    """Remove the images ``choose`` picks of those listed carrying the label ``selector``, pass by
    pass, each pass's parents left for the next: only the ids chosen, never a parent with them,
    and never through Podman's own filters, so a rule this module tests decides what goes."""
    for _ in range(LEFT_IMAGE_PASSES):
        chosen = choose(list_test_images(run, selector))
        if not chosen:
            return
        subprocess.run(
            [*run.podman, "image", "rm", "--no-prune", "--ignore", *chosen],
            env=build_env(run.home),
            capture_output=True,
            check=True,
            timeout=120,
        )


def remove_left_images(run: PodmanRun, whose: WhoseImages) -> None:
    remove_chosen_images(
        run,
        TEST_LABEL,
        lambda images: choose_left_images(images, run.run_id, datetime.now(UTC), whose),
    )


def prune_crashed_runs(run: PodmanRun, now: datetime, selector: str) -> None:
    """Remove, of the containers and images carrying the label ``selector``, those of crashed
    runs as of ``now``. The fixture passes :data:`TEST_LABEL`; a test moving ``now`` on passes
    the one label it started its container with, so it prunes nothing a run sharing the test
    Podman is using."""
    listing = subprocess.run(
        [*run.podman, "ps", "--all", "--format", "json", "--filter", f"label={selector}"],
        env=build_env(run.home),
        capture_output=True,
        check=True,
        timeout=30,
    )
    remove_containers(run, choose_crashed(json.loads(listing.stdout), run.run_id, now))
    remove_chosen_images(
        run,
        selector,
        lambda images: choose_left_images(images, run.run_id, now, WhoseImages.CRASHED_RUNS),
    )


def remove_containers(run: PodmanRun, container_ids: Sequence[str]) -> None:
    """Remove ``container_ids`` as the runner does, with their anonymous volumes; one already gone
    is passed over, as ``--force`` ignores it."""
    if not container_ids:
        return
    subprocess.run(
        [*run.podman, *build_remove_arguments(OwnedKind.CONTAINER, container_ids)],
        env=build_env(run.home),
        capture_output=True,
        check=True,
        timeout=120,
    )


def label_dockerfile(dockerfile: str, owner: ImageOwner) -> str:
    label = f"LABEL {TEST_LABEL}={owner.run_id} {BUILD_LABEL}={owner.build_id}"
    return "".join(
        f"{line}\n{label}\n" if line.startswith("FROM ") else f"{line}\n"
        for line in dockerfile.splitlines()
    )


def is_owned(listed: Mapping[str, Any], owner: ImageOwner) -> bool:
    return (listed.get("Labels") or {}).get(BUILD_LABEL) == owner.build_id


def choose_owned_images(images: Sequence[Mapping[str, Any]], owner: ImageOwner) -> list[str]:
    return [image["Id"] for image in images if is_left_unused(image) and is_owned(image, owner)]


def choose_owned_containers(
    containers: Sequence[Mapping[str, Any]], owner: ImageOwner
) -> list[str]:
    return [container["Id"] for container in containers if is_owned(container, owner)]


def list_owned_images(run: PodmanRun, owner: ImageOwner) -> list[str]:
    return [image["Id"] for image in list_test_images(run, TEST_LABEL) if is_owned(image, owner)]


def remove_owned_images(run: PodmanRun, owner: ImageOwner) -> None:
    """Remove the containers started from ``owner``'s images, which carry their image's labels,
    then every image of ``owner``'s, each once those built on it are gone."""
    env = build_env(run.home)
    listing = subprocess.run(
        [*run.podman, "ps", "--all", "--format", "json", "--filter", f"label={TEST_LABEL}"],
        env=env,
        capture_output=True,
        check=True,
        timeout=60,
    )
    remove_containers(run, choose_owned_containers(json.loads(listing.stdout), owner))
    remove_chosen_images(run, TEST_LABEL, lambda images: choose_owned_images(images, owner))


@contextmanager
def owning_images(run: PodmanRun) -> Iterator[ImageOwner]:
    """An owner for the images built in the block from Dockerfiles :func:`label_dockerfile`
    labelled with it; they, and what a failed or interrupted build of theirs left, are removed when
    the block ends, however it ends."""
    owner = ImageOwner(run.run_id, uuid.uuid4().hex)
    try:
        yield owner
    finally:
        remove_owned_images(run, owner)


def open_run(run_id: str, home: Path) -> PodmanRun:
    return PodmanRun(
        podman=choose_client(os.environ["ORBIT_TEST_CONTAINER_HOST"]),
        run_id=run_id,
        scratch=Path(os.environ["ORBIT_TEST_SCRATCH"]),
        home=home,
    )


def record_run(config: pytest.Config, run_id: str) -> None:
    config.stash[USED_RUN] = run_id
    worker_output = getattr(config, "workeroutput", None)
    if worker_output is not None:
        worker_output[RUN_OUTPUT] = run_id


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: Any, error: object) -> None:
    run_id = getattr(node, "workeroutput", {}).get(RUN_OUTPUT)
    if run_id is not None:
        node.config.stash[USED_RUN] = run_id


def list_volumes(podman: Sequence[str], home: Path, filters: Sequence[str] = ()) -> frozenset[str]:
    listing = subprocess.run(
        [*podman, "volume", "ls", "--quiet", *filters],
        env=build_env(home),
        capture_output=True,
        check=True,
        timeout=60,
    )
    return frozenset(listing.stdout.decode().split())


def choose_left_volumes(before: Collection[str], unused: Collection[str]) -> list[str]:
    return sorted(name for name in unused if name not in before)


def word_left_volumes(left: Sequence[str]) -> str:
    return (
        f"{len(left)} volume(s) no container uses came into the test Podman during this run and"
        f" are still there, left by this run or another sharing it: {', '.join(left)}"
    )


def pytest_sessionstart(session: pytest.Session) -> None:
    """Note the test Podman's volumes, when the real-Podman tests are asked for, so the session's
    end can tell those it gained: on a worker, or when Podman can't list them, nothing, as the
    real-Podman tests fail on their own against a Podman that doesn't answer and the rest don't
    need it."""
    if hasattr(session.config, "workerinput") or not ENABLED:
        return
    with tempfile.TemporaryDirectory(prefix="podman-home-") as home:
        podman = choose_client(os.environ["ORBIT_TEST_CONTAINER_HOST"])
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            session.config.stash[VOLUMES_BEFORE] = list_volumes(podman, Path(home))


def pytest_sessionfinish(session: pytest.Session) -> None:
    """Remove what the run that used the test Podman left, once every worker is done, so no
    worker of the run is still building on it, and find the unused volumes it gained since the
    session started: on a worker, nothing."""
    if hasattr(session.config, "workerinput"):
        return
    run_id = session.config.stash.get(USED_RUN, None)
    if run_id is None:
        return
    with tempfile.TemporaryDirectory(prefix="podman-home-") as home:
        run = open_run(run_id, Path(home))
        remove_left_images(run, WhoseImages.THIS_AND_CRASHED_RUNS)
        before = session.config.stash.get(VOLUMES_BEFORE, None)
        if before is not None:
            unused = list_volumes(run.podman, run.home, UNUSED_VOLUMES)
            session.config.stash[LEFT_VOLUMES] = choose_left_volumes(before, unused)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    left = terminalreporter.config.stash.get(LEFT_VOLUMES, [])
    if left:
        terminalreporter.write_sep("=", "volumes left in the test Podman", yellow=True)
        terminalreporter.write_line(word_left_volumes(left))


@pytest.fixture(scope="session")
def podman_run(
    tmp_path_factory: pytest.TempPathFactory, testrun_uid: str, pytestconfig: pytest.Config
) -> PodmanRun:
    if not ENABLED:
        pytest.skip("the real-Podman tests aren't asked for")
    run = open_run(testrun_uid, tmp_path_factory.mktemp("podman-home"))
    record_run(pytestconfig, run.run_id)
    prune_crashed_runs(run, datetime.now(UTC), TEST_LABEL)
    return run


@pytest.fixture
def test_podman(podman_run: PodmanRun, monkeypatch: pytest.MonkeyPatch) -> PodmanRun:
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
