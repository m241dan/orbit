from pathlib import Path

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


def test_every_folder_is_kept_when_the_policy_keeps_all(tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    clear_tmp_path(folder, "all", [True, True])
    assert folder.exists()


def test_the_fixtures_folder_is_still_there_during_the_test(tmp_path: Path) -> None:
    assert tmp_path.is_dir()
