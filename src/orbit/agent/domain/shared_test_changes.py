from collections.abc import Iterable, Mapping
from typing import Final

from orbit.agent.domain.path_globs import matches_path
from orbit.agent.domain.template_variables import TEST_CHANGES
from orbit.protocol import TESTS_REVIEWER

SHARED_TEST_PATHS: Final = (
    "**/conftest.py",
    "**/fixtures/**",
    "tests/*helpers*.py",
    "tests/*fakes*.py",
    "pyproject.toml",
    "setup.cfg",
    "pytest.ini",
    "tox.ini",
    "**/vitest.config.*",
    "**/jest.config.*",
    "**/playwright.config.*",
    "**/tsconfig*.json",
    "package.json",
)


def find_shared_test_changes(changed: Iterable[str]) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                path
                for path in changed
                if any(matches_path(pattern, path) for pattern in SHARED_TEST_PATHS)
            }
        )
    )


def word_test_changes(shared: Iterable[str]) -> str:
    files = ", ".join(shared)
    if not files:
        return ""
    return (
        f"This batch changed shared fixtures or test configuration: {files}."
        " Check that no test was weakened to pass."
    )


def is_briefed_on_test_changes(role: str) -> bool:
    return role == TESTS_REVIEWER


def keep_test_changes(role: str, values: Mapping[str, str]) -> Mapping[str, str]:
    """``values`` with ``{test_changes}`` left blank unless ``role`` is briefed on them."""
    if TEST_CHANGES not in values or is_briefed_on_test_changes(role):
        return values
    return {**values, TEST_CHANGES: ""}
