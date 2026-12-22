"""Commented-out TOML lines, as orbit's reference configs write each setting."""

from pathlib import Path

import pytest

from orbit.agent.external.toml_comments import (
    choose_output_path,
    render_key_line,
    render_sections,
    render_setting_line,
    write_rendered,
)


def test_a_setting_without_a_value_is_written_unset() -> None:
    assert render_setting_line("clone_dir", None) == "# clone_dir: unset"


def test_a_setting_with_a_value_is_written_as_its_key_line() -> None:
    assert render_setting_line("limit", 3) == render_key_line("limit", 3) == "# limit = 3"


def test_a_table_value_is_written_inline() -> None:
    assert render_setting_line("env", {"A": "b"}) == '# env = {A = "b"}'


def test_sections_are_joined_by_a_blank_line_and_end_with_a_newline() -> None:
    sections = [["# a", "# b"], ["# c"]]

    assert render_sections(sections) == "# a\n# b\n\n# c\n"


def test_rendered_text_is_written_in_new_parent_directories(tmp_path: Path) -> None:
    path = tmp_path / "new" / "config.toml"

    write_rendered(path, "# a\n")

    assert path.read_text(encoding="utf-8") == "# a\n"


def test_the_output_path_is_the_first_argument_after_the_program() -> None:
    assert choose_output_path(["prog", "out.toml"], Path("default.toml")) == Path("out.toml")


def test_without_arguments_the_output_path_is_the_default() -> None:
    assert choose_output_path(["prog"], Path("default.toml")) == Path("default.toml")


def test_asked_for_help_the_usage_is_printed_instead_of_a_path_chosen(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exited:
        choose_output_path(["prog", "--help"], Path("default.toml"))

    assert exited.value.code == 0
    assert capsys.readouterr().out.startswith("usage: ")


@pytest.mark.parametrize("arguments", [["--out", "x.toml"], ["-x"], ["one.toml", "two.toml"]])
def test_an_option_or_a_second_path_is_refused_with_the_usage(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        choose_output_path(["prog", *arguments], Path("default.toml"))

    assert exited.value.code == 2
    assert capsys.readouterr().err.startswith("usage: ")
