import pytest

INNER_TESTS = """
from pathlib import Path

from tests import test_load_checks


def test_an_unrelated_open(tmp_path: Path) -> None:
    unrelated = tmp_path / "unrelated.txt"
    unrelated.write_text("a file an unrelated test opens")

    unrelated.read_text()

    assert test_load_checks._opened == []
"""


def test_a_worker_that_loaded_the_load_checks_tests_records_no_unrelated_open(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, pytestconfig: pytest.Config
) -> None:
    monkeypatch.setenv("PYTHONPATH", str(pytestconfig.rootpath))
    pytester.makepyfile(test_inner=INNER_TESTS)
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider", "-n", "0")
    result.assert_outcomes(passed=1)
