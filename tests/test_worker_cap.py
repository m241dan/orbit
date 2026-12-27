import pytest

from tests.worker_cap import WORKERS_VARIABLE, cap_workers


@pytest.mark.parametrize(
    ("numprocesses", "cap_text", "workers"),
    [
        (16, "5", 5),
        (6, "5", 5),
        (5, "5", None),
        (3, "5", None),
        (0, "5", None),
        ("auto", "5", None),
        ("logical", "5", None),
        (None, "5", None),
        (16, None, None),
        (16, "", None),
        (16, "abc", None),
        (16, "0", None),
        (16, "-3", None),
        (16, "2.5", None),
        (16, " 5", None),
        (16, "\u0665", None),
    ],
)
def test_an_explicit_worker_count_is_capped_only_above_a_positive_whole_number(
    numprocesses: int | str | None, cap_text: str | None, workers: int | None
) -> None:
    assert cap_workers(numprocesses, cap_text) == workers


INNER_CONFTEST = """
from tests.conftest import pytest_cmdline_main
"""

INNER_TESTS = """
import os


def test_counts_workers() -> None:
    assert os.environ["PYTEST_XDIST_WORKER_COUNT"] == "2"
"""


def test_an_explicit_worker_count_above_the_variable_runs_that_many_workers_and_says_so(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, pytestconfig: pytest.Config
) -> None:
    monkeypatch.setenv(WORKERS_VARIABLE, "2")
    monkeypatch.setenv("PYTHONPATH", str(pytestconfig.rootpath))
    pytester.makeconftest(INNER_CONFTEST)
    pytester.makepyfile(test_inner=INNER_TESTS)
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider", "-n", "4")
    result.assert_outcomes(passed=1)
    assert result.outlines.count(f"-n 4 capped at 2 workers ({WORKERS_VARIABLE}).") == 1
