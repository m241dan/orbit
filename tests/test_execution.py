"""The package's shared default for a callback told of changes no one watches."""

from collections.abc import Callable

from orbit.execution import ignore_change


def test_ignoring_a_change_does_nothing_and_returns_none() -> None:
    note: Callable[[], object] = ignore_change
    assert note() is None
