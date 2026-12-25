from pathlib import Path

import pytest

from tests.tmp_paths import KEEP_FAILED, clear_tmp_path


def make_folder(root: Path) -> Path:
    folder = root / "a_test0"
    folder.mkdir()
    (folder / "written").write_text("a file the test wrote\n")
    return folder


def test_a_passing_tests_folder_is_deleted_as_it_ends(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    clear_tmp_path(folder, KEEP_FAILED, [True, True])
    assert not folder.exists()


def test_a_failing_tests_folder_is_kept(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    clear_tmp_path(folder, KEEP_FAILED, [True, False])
    assert (folder / "written").exists()


def test_a_test_whose_setup_failed_keeps_its_folder(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    clear_tmp_path(folder, KEEP_FAILED, [False])
    assert folder.exists()


def test_a_folder_is_kept_when_no_phase_was_recorded(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    clear_tmp_path(folder, KEEP_FAILED, [])
    assert folder.exists()


def test_every_folder_is_kept_when_the_policy_keeps_all(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    clear_tmp_path(folder, "all", [True, True])
    assert folder.exists()


def test_the_fixtures_folder_is_still_there_during_the_test(tmp_path: Path) -> None:
    assert tmp_path.is_dir()


INNER_INI = """
[pytest]
tmp_path_retention_policy = failed
asyncio_default_fixture_loop_scope = function
"""

INNER_CONFTEST = """
from tests.conftest import pytest_runtest_makereport, tmp_path
"""

INNER_TESTS = """
from pathlib import Path

import pytest

import pytest

RECORDS = Path({records!r})


def record(name: str, tmp_path: Path) -> None:
    (tmp_path / "marker").write_text(name)
    (RECORDS / name).write_text(str(tmp_path))


@pytest.fixture
def broken(tmp_path: Path) -> None:
    record("erroring", tmp_path)
    raise RuntimeError("the fixture's setup failed")


def test_passing(tmp_path: Path) -> None:
    record("passing", tmp_path)


def test_failing(tmp_path: Path) -> None:
    record("failing", tmp_path)
    assert False


def test_erroring(broken: None) -> None:
    pass
"""


def run_inner_tests(pytester: pytest.Pytester, conftest: str) -> dict[str, Path]:
    records = pytester.mkdir("records")
    pytester.makeini(INNER_INI)
    pytester.makeconftest(conftest)
    pytester.makepyfile(test_inner=INNER_TESTS.format(records=str(records)))
    result = pytester.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(passed=1, failed=1, errors=1)
    return {record.name: Path(record.read_text()) for record in records.iterdir()}


def test_only_the_passing_tests_folder_is_deleted_through_the_hook_and_fixture(
    pytester: pytest.Pytester,
) -> None:
    folders = run_inner_tests(pytester, INNER_CONFTEST)
    assert not folders["passing"].exists()
    assert (folders["failing"] / "marker").read_text() == "failing"
    assert (folders["erroring"] / "marker").read_text() == "erroring"
