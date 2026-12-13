"""Tests of the environment an agent inherits from orbit's."""

from collections.abc import Collection

import pytest

from orbit.agent.domain.inherited_env import InheritedVariables, inherit_variables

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
