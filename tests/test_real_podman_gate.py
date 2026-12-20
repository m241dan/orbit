"""When the real-Podman tests run: only with all three of their variables set; and the
user-namespace ones only with a fourth as well."""

import os

import pytest

from tests.real_podman import (
    UPSTREAM_VARIABLE,
    find_upstream_host,
    is_enabled,
    is_userns_enabled,
    needs_podman,
    needs_podman_userns,
    needs_upstream,
)

ALL_SET = {
    "ORBIT_PODMAN_TESTS": "1",
    "ORBIT_TEST_CONTAINER_HOST": "unix:///run/podman-test/podman.sock",
    "ORBIT_TEST_SCRATCH": "/scratch",
}
"""An environment giving every variable the real-Podman tests need."""

VARIABLES = tuple(ALL_SET)
"""The variables the real-Podman tests need."""


def test_the_gate_is_on_when_all_three_variables_are_set() -> None:
    assert is_enabled(ALL_SET)


@pytest.mark.parametrize("name", VARIABLES)
def test_the_gate_is_off_when_one_variable_is_missing(name: str) -> None:
    env = {key: value for key, value in ALL_SET.items() if key != name}
    assert not is_enabled(env)


@pytest.mark.parametrize("name", VARIABLES)
def test_the_gate_is_off_when_one_variable_is_empty(name: str) -> None:
    assert not is_enabled({**ALL_SET, name: ""})


def test_the_gate_is_off_when_the_tests_are_asked_for_with_another_value() -> None:
    assert not is_enabled({**ALL_SET, "ORBIT_PODMAN_TESTS": "yes"})


def test_the_gate_is_read_from_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in ALL_SET.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("ORBIT_TEST_SCRATCH")
    assert not is_enabled(os.environ)


def test_the_skip_reason_names_all_three_variables() -> None:
    reason = needs_podman.kwargs["reason"]
    assert all(name in reason for name in VARIABLES)


def test_the_userns_gate_is_on_when_all_four_variables_are_set() -> None:
    assert is_userns_enabled({**ALL_SET, "ORBIT_PODMAN_USERNS_TESTS": "1"})


def test_the_userns_gate_is_off_without_its_own_variable() -> None:
    assert not is_userns_enabled(ALL_SET)


def test_the_userns_gate_is_off_when_its_variable_has_another_value() -> None:
    assert not is_userns_enabled({**ALL_SET, "ORBIT_PODMAN_USERNS_TESTS": "yes"})


@pytest.mark.parametrize("name", VARIABLES)
def test_the_userns_gate_is_off_when_a_real_podman_variable_is_missing(name: str) -> None:
    env = {key: value for key, value in ALL_SET.items() if key != name}
    assert not is_userns_enabled({**env, "ORBIT_PODMAN_USERNS_TESTS": "1"})


def test_the_userns_skip_reason_names_all_four_variables() -> None:
    reason = needs_podman_userns.kwargs["reason"]
    assert all(name in reason for name in (*VARIABLES, "ORBIT_PODMAN_USERNS_TESTS"))


def test_the_upstream_host_is_the_one_the_variable_names() -> None:
    assert find_upstream_host({UPSTREAM_VARIABLE: "orbit"}) == "orbit"


@pytest.mark.parametrize("env", [{}, {UPSTREAM_VARIABLE: ""}])
def test_without_the_variable_there_is_no_upstream_host(env: dict[str, str]) -> None:
    assert find_upstream_host(env) is None


def test_the_upstream_skip_names_its_variable() -> None:
    assert UPSTREAM_VARIABLE in needs_upstream.kwargs["reason"]
