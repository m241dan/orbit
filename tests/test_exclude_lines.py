from orbit.agent.domain.exclude_lines import (
    add_exclude_lines,
    add_exclude_text,
    remove_exclude_lines,
    remove_exclude_text,
)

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


def test_removing_drops_the_path_under_the_header_and_the_header_left_empty() -> None:
    lines = ["*.log", HEADER, "a/"]
    assert remove_exclude_lines(lines, HEADER, ["a/"]) == ("*.log",)


def test_removing_keeps_the_header_over_the_paths_still_under_it() -> None:
    lines = ["*.log", HEADER, "a/", "b/"]
    assert remove_exclude_lines(lines, HEADER, ["a/"]) == ("*.log", HEADER, "b/")


def test_removing_leaves_the_same_path_written_above_the_header() -> None:
    lines = ["a/", HEADER, "b/"]
    assert remove_exclude_lines(lines, HEADER, ["a/"]) is None


def test_removing_without_the_header_leaves_the_lines_alone() -> None:
    assert remove_exclude_lines(["a/"], HEADER, ["a/"]) is None


def test_removing_from_a_missing_file_needs_no_writing() -> None:
    assert remove_exclude_text(None, HEADER, ["a/"]) is None


def test_adding_then_removing_gives_back_the_text_there_before() -> None:
    before = "*.log\nbuild/\n"
    added = add_exclude_text(before, HEADER, ["a/"])
    assert added is not None
    assert remove_exclude_text(added, HEADER, ["a/"]) == before
