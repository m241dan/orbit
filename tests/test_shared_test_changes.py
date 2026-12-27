import pytest

from orbit.agent.domain.shared_test_changes import (
    find_shared_test_changes,
    keep_test_changes,
    word_test_changes,
)
from orbit.protocol import BUGS_REVIEWER, TESTS_REVIEWER


@pytest.mark.parametrize(
    ("path", "shared"),
    [
        ("conftest.py", True),
        ("tests/conftest.py", True),
        ("tests/unit/conftest.py", True),
        ("tests/fixtures/repo.json", True),
        ("web/tests/fixtures/deep/a.ts", True),
        ("tests/agent_fakes.py", True),
        ("tests/telemetry_helpers.py", True),
        ("tests/unit/agent_fakes.py", False),
        ("pyproject.toml", True),
        ("setup.cfg", True),
        ("pytest.ini", True),
        ("tox.ini", True),
        ("web/vitest.config.ts", True),
        ("jest.config.js", True),
        ("web/playwright.config.ts", True),
        ("web/tsconfig.json", True),
        ("tsconfig.node.json", True),
        ("package.json", True),
        ("web/package.json", False),
        ("sub/pyproject.toml", False),
        ("src/x.py", False),
        ("tests/test_x.py", False),
        ("src/conftest_tools.py", False),
        ("docs/fixtures.md", False),
    ],
)
def test_a_changed_path_is_shared_test_setup_by_the_globs(path: str, shared: bool) -> None:
    assert find_shared_test_changes([path]) == ((path,) if shared else ())


def test_shared_test_changes_are_listed_once_and_sorted() -> None:
    changed = ["tests/conftest.py", "src/x.py", "pyproject.toml", "tests/conftest.py"]
    assert find_shared_test_changes(changed) == ("pyproject.toml", "tests/conftest.py")


def test_shared_test_changes_are_worded_as_one_paragraph_naming_each() -> None:
    assert word_test_changes(("pyproject.toml", "tests/conftest.py"), ()) == (
        "This batch changed shared fixtures or test configuration: pyproject.toml,"
        " tests/conftest.py. Check that no test was weakened to pass."
    )


def test_no_shared_test_changes_word_nothing() -> None:
    assert word_test_changes((), ()) == ""


def test_shared_and_weakened_tests_are_worded_as_one_paragraph_checked_once() -> None:
    weakened = (
        "This batch deleted tests in: tests/test_a.py.",
        "This batch removed assertions in: tests/test_b.py.",
    )
    assert word_test_changes(("tests/conftest.py",), weakened) == (
        "This batch changed shared fixtures or test configuration: tests/conftest.py."
        " This batch deleted tests in: tests/test_a.py."
        " This batch removed assertions in: tests/test_b.py."
        " Check that no test was weakened to pass."
    )


def test_weakened_tests_alone_are_worded_without_the_shared_sentence() -> None:
    weakened = ("This batch added skips in: tests/test_a.py.",)
    assert word_test_changes((), weakened) == (
        "This batch added skips in: tests/test_a.py. Check that no test was weakened to pass."
    )


def test_the_tests_lens_keeps_its_test_changes() -> None:
    values = {"test_changes": "Flagged", "title": "T"}
    assert keep_test_changes(TESTS_REVIEWER, values) == values


def test_another_lens_has_its_test_changes_blanked() -> None:
    values = {"test_changes": "Flagged", "title": "T"}
    assert keep_test_changes(BUGS_REVIEWER, values) == {"test_changes": "", "title": "T"}


def test_values_without_test_changes_are_left_as_they_are() -> None:
    assert keep_test_changes(BUGS_REVIEWER, {"title": "T"}) == {"title": "T"}
