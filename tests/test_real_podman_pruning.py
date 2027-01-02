import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.real_podman import (
    BUILD_LABEL,
    CRASHED_RUN_AGE,
    TEST_LABEL,
    ImageOwner,
    WhoseImages,
    choose_crashed,
    choose_left_images,
    choose_left_volumes,
    choose_owned_containers,
    choose_owned_images,
    label_dockerfile,
    word_left_volumes,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)

RUN_ID = "this-run"


def make_container(labels: dict[str, str] | None, age: timedelta) -> dict[str, Any]:
    return {"Id": "c1", "Labels": labels, "Created": int((NOW - age).timestamp())}


@pytest.mark.parametrize(
    ("labels", "age", "pruned"),
    [
        ({TEST_LABEL: "other-run"}, timedelta(minutes=5), False),
        ({TEST_LABEL: "other-run"}, CRASHED_RUN_AGE + timedelta(minutes=1), True),
        ({TEST_LABEL: RUN_ID}, timedelta(minutes=5), False),
        ({TEST_LABEL: RUN_ID}, CRASHED_RUN_AGE * 10, False),
        ({"other": "label"}, CRASHED_RUN_AGE * 10, False),
        ({}, CRASHED_RUN_AGE * 10, False),
        (None, CRASHED_RUN_AGE * 10, False),
    ],
    ids=[
        "another run's recent container is kept",
        "another run's container from before the cutoff is pruned",
        "this run's recent container is kept",
        "this run's old container is kept",
        "an old container with other labels is ignored",
        "an old container without labels is ignored",
        "an old container with null labels is ignored",
    ],
)
def test_only_old_containers_of_other_runs_are_chosen(
    labels: dict[str, str] | None, age: timedelta, pruned: bool
) -> None:
    chosen = choose_crashed([make_container(labels, age)], RUN_ID, NOW)
    assert chosen == (["c1"] if pruned else [])


def make_image(
    labels: dict[str, str] | None,
    age: timedelta,
    dangling: bool = True,
    names: list[str] | None = None,
    containers: int = 0,
) -> dict[str, Any]:
    shown = {"Dangling": True} if dangling else {}
    named = {"Names": names} if names is not None else {}
    return {
        "Id": "i1",
        "RepoTags": None,
        "Labels": labels,
        "Containers": containers,
        "Created": int((NOW - age).timestamp()),
        **shown,
        **named,
    }


OLD = CRASHED_RUN_AGE + timedelta(minutes=1)

YOUNG = timedelta(minutes=5)

OWN = {TEST_LABEL: RUN_ID, BUILD_LABEL: "b1"}

OTHERS = {TEST_LABEL: "other-run", BUILD_LABEL: "b2"}


@pytest.mark.parametrize(
    ("image", "whose", "removed"),
    [
        (make_image(OWN, YOUNG), WhoseImages.THIS_AND_CRASHED_RUNS, True),
        (make_image(OWN, YOUNG), WhoseImages.CRASHED_RUNS, False),
        (make_image(OWN, YOUNG, dangling=False), WhoseImages.THIS_AND_CRASHED_RUNS, False),
        (make_image(OWN, YOUNG, containers=1), WhoseImages.THIS_AND_CRASHED_RUNS, False),
        (make_image(OTHERS, YOUNG), WhoseImages.THIS_AND_CRASHED_RUNS, False),
        (make_image(OTHERS, OLD), WhoseImages.CRASHED_RUNS, True),
        (make_image(OTHERS, OLD), WhoseImages.THIS_AND_CRASHED_RUNS, True),
        (make_image(OTHERS, OLD, dangling=False), WhoseImages.CRASHED_RUNS, False),
        (make_image(OTHERS, OLD, containers=1), WhoseImages.CRASHED_RUNS, False),
        (make_image(None, OLD), WhoseImages.THIS_AND_CRASHED_RUNS, False),
        (make_image({"other": "label"}, OLD), WhoseImages.THIS_AND_CRASHED_RUNS, False),
        (
            make_image(OWN, OLD, names=["docker.io/library/debian:bookworm-slim"]),
            WhoseImages.THIS_AND_CRASHED_RUNS,
            False,
        ),
        (
            make_image(None, OLD * 10, dangling=False, names=["docker.io/library/python:3.14"]),
            WhoseImages.THIS_AND_CRASHED_RUNS,
            False,
        ),
    ],
    ids=[
        "this run's dangling image is removed as the run ends",
        "this run's dangling image is kept as a worker starts",
        "this run's image with an image built on it waits for that one to go",
        "this run's image a container uses is kept",
        "another run's young image is kept",
        "another run's old image is removed as a worker starts",
        "another run's old image is removed as the run ends",
        "another run's old image with an image built on it waits for that one to go",
        "another run's old image a container uses is kept",
        "an image without labels is ignored",
        "an image with other labels is ignored",
        "a tagged image is kept though it carries this run's label",
        "a tagged base image is kept",
    ],
)
def test_a_run_removes_only_its_own_and_crashed_runs_dangling_images(
    image: dict[str, Any], whose: WhoseImages, removed: bool
) -> None:
    chosen = choose_left_images([image], RUN_ID, NOW, whose)
    assert chosen == (["i1"] if removed else [])


OWNER = ImageOwner(RUN_ID, "b1")


@pytest.mark.parametrize(
    ("image", "removed"),
    [
        (make_image(OWN, YOUNG), True),
        (make_image({TEST_LABEL: RUN_ID, BUILD_LABEL: "b3"}, YOUNG), False),
        (make_image({TEST_LABEL: RUN_ID}, YOUNG), False),
        (make_image(OTHERS, OLD), False),
        (make_image(OWN, YOUNG, dangling=False), False),
        (make_image(OWN, YOUNG, containers=1), False),
        (make_image(OWN, YOUNG, names=["localhost/kept:latest"]), False),
        (make_image(None, YOUNG), False),
    ],
    ids=[
        "the owner's dangling image is removed",
        "another test's image of this run is kept",
        "an image of this run without a build label is kept",
        "another run's old image is kept",
        "the owner's image with an image built on it waits for that one to go",
        "the owner's image a container uses waits for the container to go",
        "a tagged image is kept",
        "an image without labels is ignored",
    ],
)
def test_an_owner_removes_only_its_own_dangling_images(
    image: dict[str, Any], removed: bool
) -> None:
    assert choose_owned_images([image], OWNER) == (["i1"] if removed else [])


def test_an_owner_removes_only_the_containers_carrying_its_build_label() -> None:
    containers: list[dict[str, Any]] = [
        {"Id": "c1", "Labels": OWN},
        {"Id": "c2", "Labels": {TEST_LABEL: RUN_ID, BUILD_LABEL: "b3"}},
        {"Id": "c3", "Labels": {TEST_LABEL: RUN_ID}},
        {"Id": "c4", "Labels": None},
    ]

    assert choose_owned_containers(containers, OWNER) == ["c1"]


RECORDED_IMAGES = """[
 {"Id": "6615fde23c2e", "ParentId": "12b4aeae4236", "RepoTags": null, "RepoDigests": [],
  "Labels": {"io.buildah.version": "1.41.5", "orbit.runner": "test911f", "orbit.test": "other-run",
   "orbit.test.build": "b2"},
  "Containers": 0, "Dangling": true, "Created": 1797508800},
 {"Id": "2facf4106d52", "ParentId": "362aa3ebc333", "RepoTags": null, "RepoDigests": [],
  "Labels": {"io.buildah.version": "1.41.5", "orbit.test": "this-run", "orbit.test.build": "b1"},
  "Containers": 0, "Dangling": true, "Created": 1797508801},
 {"Id": "362aa3ebc333", "ParentId": "", "RepoTags": null,
  "RepoDigests": ["docker.io/library/debian@sha256:89752e4ca018"], "Labels": null,
  "Containers": 0, "Names": ["docker.io/library/debian:bookworm-slim"], "Created": 1797552000}
]"""
"""What ``podman images --all --format json`` printed of two runs' builds made at the same time,
cut to the fields the rule reads, and the tagged base they were built on."""


def test_another_runs_image_built_at_the_same_time_is_left_as_this_run_ends() -> None:
    images = json.loads(RECORDED_IMAGES)
    built = datetime.fromtimestamp(1797508801, UTC)

    chosen = choose_left_images(images, RUN_ID, built, WhoseImages.THIS_AND_CRASHED_RUNS)

    assert chosen == ["2facf4106d52"]


def test_every_stage_of_a_dockerfile_is_labelled_right_after_its_from() -> None:
    dockerfile = "FROM base AS tools\nRUN make\nFROM scratch\nCOPY --from=tools /out /out"

    labelled = label_dockerfile(dockerfile, ImageOwner(RUN_ID, "b1"))

    label = f"LABEL {TEST_LABEL}={RUN_ID} {BUILD_LABEL}=b1"
    assert labelled == (
        f"FROM base AS tools\n{label}\nRUN make\nFROM scratch\n{label}\n"
        "COPY --from=tools /out /out\n"
    )


def test_only_unused_volumes_gained_since_the_session_started_are_left_ones() -> None:
    chosen = choose_left_volumes({"old", "in-use"}, {"old", "new-b", "new-a"})

    assert chosen == ["new-a", "new-b"]


def test_the_left_volumes_warning_counts_and_names_them() -> None:
    assert word_left_volumes(["v1", "v2"]) == (
        "2 volume(s) no container uses came into the test Podman during this run and are still"
        " there, left by this run or another sharing it: v1, v2"
    )


INNER_CONFTEST = """
import os
from pathlib import Path

import tests.real_podman as real_podman
from tests.real_podman import pytest_sessionfinish, pytest_testnodedown


def record_removal(run, whose):
    with Path(os.environ["REMOVALS"]).open("a") as removals:
        removals.write(f"{run.run_id} {whose.name}\\n")


real_podman.remove_left_images = record_removal
"""

INNER_TESTS = """
from tests.real_podman import record_run


def test_uses_the_test_podman(pytestconfig) -> None:
    record_run(pytestconfig, "run-1")


def test_uses_nothing() -> None:
    pass
"""

UNUSED_TESTS = """
def test_uses_nothing() -> None:
    pass
"""


VOLUMES_CONFTEST = f"""{INNER_CONFTEST}
from tests.real_podman import pytest_sessionstart, pytest_terminal_summary


def list_volumes(podman, home, filters=()):
    return frozenset(os.environ["VOLUMES_AFTER" if filters else "VOLUMES_BEFORE"].split())


real_podman.list_volumes = list_volumes
"""


@dataclass(frozen=True)
class InnerSession:
    conftest: str
    tests: str
    workers: str


def run_session(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    pytestconfig: pytest.Config,
    session: InnerSession,
) -> pytest.RunResult:
    monkeypatch.setenv("PYTHONPATH", str(pytestconfig.rootpath))
    monkeypatch.setenv("REMOVALS", str(pytester.path / "removals.txt"))
    monkeypatch.setenv("ORBIT_TEST_CONTAINER_HOST", "unix:///nowhere.sock")
    monkeypatch.setenv("ORBIT_TEST_SCRATCH", str(pytester.path))
    pytester.makeconftest(session.conftest)
    pytester.makepyfile(test_inner=session.tests)
    return pytester.runpytest_subprocess("-p", "no:cacheprovider", "-n", session.workers)


def run_inner_session(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    pytestconfig: pytest.Config,
    tests: str,
    workers: str,
) -> list[str]:
    session = InnerSession(INNER_CONFTEST, tests, workers)
    result = run_session(pytester, monkeypatch, pytestconfig, session)
    result.assert_outcomes(passed=tests.count("def test_"))
    removals = pytester.path / "removals.txt"
    return removals.read_text().splitlines() if removals.exists() else []


def run_volumes_session(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    pytestconfig: pytest.Config,
    volumes_after: str,
) -> str:
    monkeypatch.setenv("ORBIT_PODMAN_TESTS", "1")
    monkeypatch.setenv("VOLUMES_BEFORE", "old")
    monkeypatch.setenv("VOLUMES_AFTER", volumes_after)
    session = InnerSession(VOLUMES_CONFTEST, INNER_TESTS, "2")
    result = run_session(pytester, monkeypatch, pytestconfig, session)
    result.assert_outcomes(passed=INNER_TESTS.count("def test_"))
    return result.stdout.str()


def test_a_session_warns_of_the_unused_volumes_it_gained_naming_them(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, pytestconfig: pytest.Config
) -> None:
    output = run_volumes_session(pytester, monkeypatch, pytestconfig, "old leaked")

    assert word_left_volumes(["leaked"]) in output


def test_a_session_that_gained_no_unused_volume_warns_of_none(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, pytestconfig: pytest.Config
) -> None:
    output = run_volumes_session(pytester, monkeypatch, pytestconfig, "old")

    assert "volumes left in the test Podman" not in output


@pytest.mark.parametrize("workers", ["2", "0"])
def test_a_session_that_used_the_test_podman_removes_its_runs_images_once_at_its_end(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    pytestconfig: pytest.Config,
    workers: str,
) -> None:
    removals = run_inner_session(pytester, monkeypatch, pytestconfig, INNER_TESTS, workers)

    assert removals == ["run-1 THIS_AND_CRASHED_RUNS"]


def test_a_session_that_never_used_the_test_podman_removes_no_images(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, pytestconfig: pytest.Config
) -> None:
    removals = run_inner_session(pytester, monkeypatch, pytestconfig, UNUSED_TESTS, "2")

    assert removals == []
