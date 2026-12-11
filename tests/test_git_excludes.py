"""A git exclude file read and written whole: made when missing, left untouched when it holds
the lines, and a failure to read or write it raised as ``ExcludeFailed``."""

from pathlib import Path

import pytest

from orbit.agent.external.git_excludes import ExcludeFailed, add_excludes

HEADER = "# Added by orbit:"


def test_a_missing_exclude_file_and_its_directory_are_made(tmp_path: Path) -> None:
    exclude = tmp_path / "info" / "exclude"
    add_excludes(exclude, HEADER, ["a/"])
    assert exclude.read_text() == f"{HEADER}\na/\n"


def test_a_file_without_a_trailing_newline_gets_the_lines_on_their_own(tmp_path: Path) -> None:
    exclude = tmp_path / "exclude"
    exclude.write_text("*.log")
    add_excludes(exclude, HEADER, ["a/"])
    assert exclude.read_text() == f"*.log\n{HEADER}\na/\n"


def test_a_file_holding_every_path_is_left_untouched(tmp_path: Path) -> None:
    exclude = tmp_path / "exclude"
    exclude.write_text("a/")  # Without a trailing newline, which a rewrite would add.
    add_excludes(exclude, HEADER, ["a/"])
    assert exclude.read_text() == "a/"


def test_a_file_that_cant_be_decoded_raises_exclude_failed(tmp_path: Path) -> None:
    exclude = tmp_path / "exclude"
    exclude.write_bytes(b"# \xff\n")
    with pytest.raises(ExcludeFailed, match="utf-8"):
        add_excludes(exclude, HEADER, ["a/"])


def test_a_directory_that_cant_be_made_raises_exclude_failed(tmp_path: Path) -> None:
    (tmp_path / "info").write_text("")  # Not a directory.
    with pytest.raises(ExcludeFailed):
        add_excludes(tmp_path / "info" / "exclude", HEADER, ["a/"])
