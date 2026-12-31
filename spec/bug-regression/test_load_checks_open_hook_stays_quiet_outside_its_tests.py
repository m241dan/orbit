from pathlib import Path

from tests import test_load_checks


def test_opening_a_file_outside_the_load_checks_tests_is_not_recorded(tmp_path: Path) -> None:
    unrelated = tmp_path / "unrelated.txt"
    unrelated.write_text("a file an unrelated test opens\n")
    test_load_checks._opened.clear()

    unrelated.read_text()

    assert test_load_checks._opened == []
