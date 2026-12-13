"""The lines orbit adds to a git exclude file: its header once, each path once, after the lines
already there, and nothing to write when every path is there."""

from orbit.agent.domain.exclude_lines import add_exclude_lines, add_exclude_text

HEADER = "# Added by orbit:"


def test_an_empty_file_gains_the_header_and_the_paths_sorted() -> None:
    assert add_exclude_lines([], HEADER, {"b/", "a/"}) == (HEADER, "a/", "b/")


def test_the_lines_already_there_are_kept_in_order_before_the_new_ones() -> None:
    lines = ["*.log", "# mine", "build/"]
    assert add_exclude_lines(lines, HEADER, ["a/"]) == ("*.log", "# mine", "build/", HEADER, "a/")


def test_a_header_already_there_isnt_repeated() -> None:
    lines = [HEADER, "a/"]
    assert add_exclude_lines(lines, HEADER, ["a/", "b/"]) == (HEADER, "a/", "b/")


def test_each_path_is_added_once_however_often_it_is_named() -> None:
    assert add_exclude_lines([], HEADER, ["a/", "a/"]) == (HEADER, "a/")


def test_only_the_missing_paths_are_added() -> None:
    lines = ["*.log", "b/"]
    assert add_exclude_lines(lines, HEADER, ["a/", "b/"]) == ("*.log", "b/", HEADER, "a/")


def test_nothing_is_written_when_every_path_is_there() -> None:
    assert add_exclude_lines(["b/", HEADER, "a/"], HEADER, ["a/", "b/"]) is None


def test_nothing_is_written_when_no_paths_are_given() -> None:
    assert add_exclude_lines([], HEADER, []) is None


def test_a_file_without_a_trailing_newline_keeps_its_last_line_whole() -> None:
    lines = "*.log\nbuild/".splitlines()
    assert add_exclude_lines(lines, HEADER, ["a/"]) == ("*.log", "build/", HEADER, "a/")


def test_a_missing_file_gains_the_header_and_the_paths_as_text() -> None:
    assert add_exclude_text(None, HEADER, ["a/"]) == f"{HEADER}\na/\n"


def test_a_files_text_gains_the_missing_paths_on_lines_of_their_own() -> None:
    assert add_exclude_text("*.log", HEADER, ["a/"]) == f"*.log\n{HEADER}\na/\n"


def test_text_holding_every_path_needs_no_writing() -> None:
    assert add_exclude_text("a/", HEADER, ["a/"]) is None
