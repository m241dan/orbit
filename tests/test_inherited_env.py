"""Tests of the environment an agent or a step inherits from orbit's."""

from collections.abc import Collection

import pytest

from orbit.agent.domain.inherited_env import (
    PODMAN_DROPPED_VARIABLES,
    InheritedVariables,
    StepPlaceKind,
    build_agent_env,
    choose_step_env,
    inherit_variables,
)
from orbit.agent.domain.mounts import AGENT_HOME

ENVIRON = {"A": "1", "B": "2", "C": "3"}
"""An environment of three variables."""


@pytest.mark.parametrize(
    ("environ", "allowed", "dropped", "expected"),
    [
        (ENVIRON, InheritedVariables.EVERY_VARIABLE, {"B"}, {"A": "1", "C": "3"}),
        (ENVIRON, {"A", "B"}, {"B"}, {"A": "1"}),
        (ENVIRON, {"A", "Z"}, set(), {"A": "1"}),
        (ENVIRON, InheritedVariables.EVERY_VARIABLE, set(), ENVIRON),
        ({}, InheritedVariables.EVERY_VARIABLE, set(), {}),
        ({}, {"A"}, set(), {}),
    ],
)
def test_inherit_variables_keeps_the_allowed_variables_less_the_dropped(
    environ: dict[str, str],
    allowed: Collection[str] | InheritedVariables,
    dropped: Collection[str],
    expected: dict[str, str],
) -> None:
    assert inherit_variables(environ, allowed, dropped) == expected


def test_podman_inherits_every_variable_but_its_user_namespace_and_container_host() -> None:
    environ = {"PODMAN_USERNS": "keep-id", "CONTAINER_HOST": "unix:///x.sock", "HOME": "/h"}

    inherited = inherit_variables(
        environ, InheritedVariables.EVERY_VARIABLE, PODMAN_DROPPED_VARIABLES
    )

    assert inherited == {"HOME": "/h"}


@pytest.mark.parametrize(
    ("environ", "place_kind", "expected"),
    [
        (ENVIRON, StepPlaceKind.HOST, {**ENVIRON, "NO_COLOR": "1"}),
        ({"A": "1", "NO_COLOR": ""}, StepPlaceKind.HOST, {"A": "1", "NO_COLOR": "1"}),
        ({}, StepPlaceKind.HOST, {"NO_COLOR": "1"}),
        (ENVIRON, StepPlaceKind.CONTAINER, {"NO_COLOR": "1"}),
        ({"SECRET": "x", "NO_COLOR": ""}, StepPlaceKind.CONTAINER, {"NO_COLOR": "1"}),
        ({}, StepPlaceKind.CONTAINER, {"NO_COLOR": "1"}),
    ],
)
def test_choose_step_env_gives_the_host_the_environment_and_a_container_only_no_color(
    environ: dict[str, str], place_kind: StepPlaceKind, expected: dict[str, str]
) -> None:
    assert choose_step_env(environ, place_kind) == expected


def test_an_agent_in_a_container_has_only_its_own_variables_and_the_containers_home() -> None:
    own = {"ORBIT_AGENT_TOKEN": "secret", "MCP_TOOL_TIMEOUT": "1800000"}
    assert build_agent_env(own) == {**own, "HOME": AGENT_HOME}
