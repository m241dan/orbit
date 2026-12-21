"""The runner's test Podman: given to a check's container that asks for it, as binds at their own
paths and the variables pointing its tests there, and refused to every other container and by a
runner without one."""

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.containers import BindMount, ContainerKind, ContainerSpec
from orbit.agent.domain.runner_checks import RunnerAccepted, RunnerRefused
from orbit.agent.domain.runner_rules import (
    PodmanForTests,
    build_pod_run_arguments,
    build_run_arguments,
    check_test_access,
    check_test_podman,
    grant_test_access,
    list_test_sources,
)
from orbit.agent.external.podman_runner import ContainerRefused, PodmanRunner, RunnerSettings

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"

RUNNER_ID = "testrunner"

TEST_PODMAN = PodmanForTests("/run/podman-test/podman.sock", "/var/lib/orbit-test")
"""A runner's test Podman, at the paths the habitat-dev stack gives it."""

SPEC = ContainerSpec(
    image="debian",
    user="root",
    binds=(BindMount("/scratch/checkouts/task-1", "/scratch/checkouts/task-1", "overlay"),),
    env={"HTTPS_PROXY": "http://gateway:3128"},
    network="open",
    memory=None,
    cpus=None,
    labels={},
)
"""A spec with one bind and one variable, of no kind, asking for no test Podman."""

CHECK = replace(SPEC, kind="check", test_access="test-podman")
"""A check's spec asking for the test Podman."""

TEST_ENV = {
    "ORBIT_TEST_CONTAINER_HOST": "unix:///run/podman-test/podman.sock",
    "ORBIT_TEST_SCRATCH": "/var/lib/orbit-test",
    "ORBIT_PODMAN_TESTS": "1",
    "ORBIT_PODMAN_USERNS_TESTS": "1",
}
"""The variables a check's container is given with the test Podman."""


def test_a_checks_spec_asking_for_the_test_podman_is_accepted() -> None:
    assert check_test_access((CHECK,), TEST_PODMAN) == RunnerAccepted()


def test_a_check_given_the_test_podman_gets_its_directories_and_variables() -> None:
    granted = grant_test_access(CHECK, TEST_PODMAN)

    assert granted.binds == (
        *SPEC.binds,
        BindMount("/run/podman-test", "/run/podman-test", "writable"),
        BindMount("/var/lib/orbit-test", "/var/lib/orbit-test", "writable"),
    )
    assert granted.env == {**SPEC.env, **TEST_ENV}


def test_the_test_podmans_variables_override_the_specs_own_by_those_names() -> None:
    spec = replace(
        CHECK,
        env={
            **SPEC.env,
            "ORBIT_TEST_CONTAINER_HOST": "unix:///run/orbit/runner.sock",
            "ORBIT_PODMAN_TESTS": "0",
        },
    )

    granted = grant_test_access(spec, TEST_PODMAN)

    assert granted.env["ORBIT_TEST_CONTAINER_HOST"] == "unix:///run/podman-test/podman.sock"
    assert granted.env["ORBIT_PODMAN_TESTS"] == "1"
    assert granted.env["HTTPS_PROXY"] == "http://gateway:3128"


@pytest.mark.parametrize("kind", ["turn", "other"])
def test_a_spec_not_a_checks_asking_for_the_test_podman_is_refused(kind: ContainerKind) -> None:
    spec = replace(CHECK, kind=kind)

    assert check_test_access((spec,), TEST_PODMAN) == RunnerRefused(
        f"only a check's container may reach the test Podman, not a {kind}'s"
    )


def test_a_runner_without_a_test_podman_refuses_a_check_asking_for_it() -> None:
    assert check_test_access((CHECK,), None) == RunnerRefused(
        "the runner has no test Podman (--test-socket and --test-scratch)"
    )


def test_a_pod_with_one_turn_asking_for_the_test_podman_is_refused() -> None:
    turn = replace(CHECK, kind="turn")

    assert isinstance(check_test_access((CHECK, turn), TEST_PODMAN), RunnerRefused)


@pytest.mark.parametrize("kind", ["check", "turn", "other"])
def test_a_spec_asking_for_no_test_podman_is_accepted_and_left_alone(kind: ContainerKind) -> None:
    spec = replace(SPEC, kind=kind)

    assert check_test_access((spec,), None) == RunnerAccepted()
    assert grant_test_access(spec, TEST_PODMAN) == spec


def test_the_test_sources_are_the_sockets_directory_and_the_scratch_each_its_own_path() -> None:
    assert list_test_sources(TEST_PODMAN) == {
        "/run/podman-test": "/run/podman-test",
        "/var/lib/orbit-test": "/var/lib/orbit-test",
    }
    assert list_test_sources(None) == {}


def test_a_test_podman_at_ordinary_paths_can_be_mounted() -> None:
    assert check_test_podman(TEST_PODMAN) == ()


@pytest.mark.parametrize(
    ("test_podman", "named"),
    [
        (PodmanForTests("/run/a:b/podman.sock", "/var/lib/orbit-test"), "/run/a:b"),
        (PodmanForTests("/run/podman-test/podman.sock", "/proc/scratch"), "/proc/scratch"),
        (PodmanForTests("/run/podman-test/podman.sock", "relative"), "relative"),
    ],
)
def test_a_test_podman_that_cant_be_mounted_at_its_own_path_is_refused_naming_it(
    test_podman: PodmanForTests, named: str
) -> None:
    reasons = check_test_podman(test_podman)

    assert reasons
    assert repr(named) in reasons[0]


def make_runner(
    tmp_path: Path, scenario: dict[str, Any], test_podman: PodmanForTests | None
) -> tuple[PodmanRunner, Path]:
    """A runner with no roots and ``test_podman``, whose Podman is the stand-in answering
    ``scenario``, and the scenario's path."""
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario_path))
    return PodmanRunner(
        podman, RUNNER_ID, [], RunnerSettings(test_podman=test_podman)
    ), scenario_path


def calls(scenario_path: Path) -> list[list[str]]:
    """The arguments of each call the stand-in recorded, oldest first; none when it never ran."""
    path = Path(f"{scenario_path}.calls")
    if not path.exists():
        return []
    return [json.loads(line)["argv"] for line in path.read_text().splitlines()]


UNBOUND_CHECK = replace(CHECK, binds=())
"""A check's spec asking for the test Podman, binding nothing of its own, as a runner with no
roots accepts."""


async def test_the_runner_starts_a_check_with_the_test_podman_mounted(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, TEST_PODMAN)

    await runner.start(UNBOUND_CHECK)

    granted = grant_test_access(UNBOUND_CHECK, TEST_PODMAN)
    sources = list_test_sources(TEST_PODMAN)
    assert calls(scenario) == [list(build_run_arguments(granted, RUNNER_ID, sources, 0))]
    assert "ORBIT_PODMAN_TESTS=1" in calls(scenario)[0]


async def test_the_runner_refuses_a_turn_asking_for_the_test_podman_calling_no_podman(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, TEST_PODMAN)

    with pytest.raises(ContainerRefused, match="only a check's container"):
        await runner.start(replace(UNBOUND_CHECK, kind="turn"))

    assert calls(scenario) == []


async def test_a_runner_without_a_test_podman_refuses_to_start_a_check_asking_for_it(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "abc123\n"}}, None)

    with pytest.raises(ContainerRefused, match="no test Podman"):
        await runner.start(UNBOUND_CHECK)

    assert calls(scenario) == []


async def test_the_runner_starts_a_pods_check_with_the_test_podman_mounted(tmp_path: Path) -> None:
    runner, scenario = make_runner(
        tmp_path, {"pod create": {"stdout": "pod1\n"}, "run": {"stdout": "c1\n"}}, TEST_PODMAN
    )
    check = replace(UNBOUND_CHECK, network="none")

    await runner.start_pod([check], {})

    granted = grant_test_access(check, TEST_PODMAN)
    sources = list_test_sources(TEST_PODMAN)
    assert calls(scenario)[1] == list(build_pod_run_arguments(granted, "pod1", RUNNER_ID, sources))


async def test_the_runner_refuses_a_pod_whose_turn_asks_for_the_test_podman(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {"pod create": {"stdout": "pod1\n"}}, TEST_PODMAN)
    turn = replace(UNBOUND_CHECK, network="none", kind="turn")

    with pytest.raises(ContainerRefused, match="only a check's container"):
        await runner.start_pod([turn], {})

    assert calls(scenario) == []
