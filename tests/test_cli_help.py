"""The CLI's help: every command, and each command's options, listed."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.core import TyperCommand, TyperGroup
from typer.testing import CliRunner

from orbit.cli import app
from tests.snapshots import check_snapshot

runner = CliRunner()

_CHAT = ("--workspace", "--new", "--name", "--connect", "--token-file", "--local")

_CONNECTION = ("--connect", "--remote", "--token-file", "--ca", "--cert", "--key")

_BACKEND = (
    "--model",
    "--tools",
    "--runtime",
    "--review",
    "--usage",
    "--profile",
    "--state-dir",
    "--config-dir",
)


@pytest.mark.parametrize(
    ("args", "listed"),
    [
        ([], ("serve", "status", "init", "config", "version", "db", "token", "certs")),
        (["serve"], (*_BACKEND, "--add", "--host", "--port")),
        (["status"], (*_CONNECTION, "--json", "--state-dir", "--config-dir")),
        (
            ["init"],
            (
                "--workspace",
                "-C",
                "--update",
                "--force",
                "--roles",
                "--skill",
                "--user",
                "--config-dir",
            ),
        ),
        (["config"], ("show",)),
        (
            ["config", "show"],
            ("KEY", "--workspace", "-C", "--json", "--full", "--skills", "--config-dir"),
        ),
        (["db"], ("backup",)),
        (["db", "backup"], ("PATH", "--force", "--state-dir")),
        (["token"], ("rotate", "ensure")),
        (["token", "ensure"], ("--config-dir",)),
        (["token", "rotate"], ("--config-dir",)),
        (["certs"], ("init", "server", "client", "list")),
        (["certs", "init"], ("NAMES", "--key-type", "--days", "--force", "--config-dir")),
        (["certs", "server"], ("NAMES", "--key-type", "--days", "--ca-key", "--config-dir")),
        (
            ["certs", "client"],
            (
                "NAME",
                "--key-type",
                "--days",
                "--ca-key",
                "--force",
                "--bundle",
                "--url",
                "--config-dir",
            ),
        ),
        (["certs", "list"], ("--config-dir",)),
    ],
)
def test_help_lists_the_commands_and_options(args: list[str], listed: tuple[str, ...]) -> None:
    result = runner.invoke(app, [*args, "--help"], env={"COLUMNS": "200"})

    assert result.exit_code == 0, result.output
    for name in listed:
        assert name in result.output


HELP_ENVIRONMENT: dict[str, str | None] = {
    "COLUMNS": "200",
    "LINES": "50",
    "NO_COLOR": "1",
    "FORCE_COLOR": None,
    "TTY_COMPATIBLE": None,
    "TTY_INTERACTIVE": None,
}
"""The environment every command's help renders in, so rich lays it out the same anywhere."""


def list_command_paths(command: object, path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """The path of ``command`` and of every command below it, hidden ones included, sorted by
    name at each level."""
    below = (
        [
            found
            for name in sorted(command.commands)
            for found in list_command_paths(command.commands[name], (*path, name))
        ]
        if isinstance(command, TyperGroup)
        else []
    )
    return [path, *below]


def render_help(path: tuple[str, ...]) -> str:
    """The ``--help`` of the command at ``path``, under a header line naming it."""
    result = runner.invoke(app, [*path, "--help"], env=HELP_ENVIRONMENT)
    assert result.exit_code == 0, result.output
    return f"=== {' '.join(('orbit', *path))}\n{result.output}"


def test_every_commands_help_matches_its_snapshot() -> None:
    paths = list_command_paths(typer.main.get_command(app))

    check_snapshot("cli-help.txt", "".join(render_help(path) for path in paths))


@pytest.mark.parametrize(
    "args",
    [
        ["serve", "--no-worktree"],
        ["overview", "--no-commit"],
    ],
)
def test_the_flags_that_ran_agents_in_the_working_tree_are_gone(args: list[str]) -> None:
    result = runner.invoke(app, args)

    assert result.exit_code == 2
    assert f"No such option: {args[1]}" in result.stderr


def test_the_model_option_lists_claudes_aliases_from_the_packages_table() -> None:
    result = runner.invoke(app, ["serve", "--help"], env={"COLUMNS": "200"})

    assert "fable, opus, sonnet, haiku" in " ".join(result.output.split())


def test_init_help_describes_force_for_the_user_config_as_well_as_the_projects() -> None:
    result = runner.invoke(app, ["init", "--help"], env={"COLUMNS": "200"})

    text = " ".join(result.output.replace("│", " ").split())
    assert "Replace an existing .orbit/config.toml, or with --user your own config.toml," in text


@pytest.mark.parametrize(
    ("args", "shown"),
    [
        (
            ["serve"],
            ("[storage] sets", "[server] how orbit serve listens", "[remotes] the control"),
        ),
        (
            ["serve"],
            ("[server] host in your config.toml", "[roles.<name>]", "your [roles] runtime"),
        ),
        (["serve"], ("[runtimes.claude.models] adds",)),
        (["status"], ("[remotes.NAME]",)),
        (["config", "show"], ("the [[skills]] entries", "[storage], [server], [telemetry],")),
        (["certs", "client"], ("the port in [server]",)),
        (["certs", "list"], ("in [server] revoked",)),
    ],
)
def test_help_shows_config_tables_in_brackets_literally(
    args: list[str], shown: tuple[str, ...]
) -> None:
    result = runner.invoke(app, [*args, "--help"], env={"COLUMNS": "200"})

    text = " ".join(result.output.replace("│", " ").split())
    for words in shown:
        assert words in text


UNESCAPED_BRACKET = re.compile(r"(?<!\\)\[(?=[a-z\[])")
"""A ``[`` that rich would read as the start of a style tag: unescaped, before a lowercase letter
or another ``[``. ``[[skills]]`` escaped is ``[\\[skills]]``, whose first ``[`` comes before a
backslash."""


def find_command(command: object, path: tuple[str, ...]) -> TyperCommand | TyperGroup:
    """The command at ``path`` below ``command``."""
    if not path:
        assert isinstance(command, TyperCommand | TyperGroup)
        return command
    assert isinstance(command, TyperGroup)
    return find_command(command.commands[path[0]], path[1:])


def list_unescaped_helps(path: tuple[str, ...]) -> list[str]:
    """The command at ``path`` and each of its parameters, named, whose help leaves a config
    table's bracket unescaped."""
    command = find_command(typer.main.get_command(app), path)
    helps = [
        ("help", command.help),
        *((f"parameter {param.name}", getattr(param, "help", None)) for param in command.params),
    ]
    return [
        f"{' '.join(('orbit', *path))}: {where}"
        for where, text in helps
        if text is not None and UNESCAPED_BRACKET.search(text)
    ]


def test_no_help_text_leaves_a_config_tables_bracket_for_rich_to_drop() -> None:
    paths = list_command_paths(typer.main.get_command(app))

    assert [found for path in paths for found in list_unescaped_helps(path)] == []


@pytest.mark.parametrize(
    "text", ["the [server] table", "the [[skills]] entries", "as [roles.<name>]", "[bold red]"]
)
def test_a_bracket_before_a_lowercase_letter_or_another_bracket_counts_as_unescaped(
    text: str,
) -> None:
    assert UNESCAPED_BRACKET.search(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "the \\[server] table",
        "the [\\[skills]] entries",
        "orbit [OPTIONS] COMMAND",
        "[BOLD]loud[/BOLD]",
        "no brackets at all",
    ],
)
def test_escaped_brackets_metavars_and_capitalised_markup_pass(text: str) -> None:
    assert UNESCAPED_BRACKET.search(text) is None


def test_python_isolated_dash_m_orbit_runs_as_orbit_whatever_the_python_variables(
    tmp_path: Path,
) -> None:
    shadowing = tmp_path / "site-packages"
    (shadowing / "pydantic").mkdir(parents=True)
    (shadowing / "pydantic" / "__init__.py").write_text("raise ImportError('shadowed')\n")
    environment = {
        **os.environ,
        "PYTHONPATH": str(shadowing),
        "PYTHONHOME": str(tmp_path / "nowhere"),
        "COLUMNS": "200",
    }

    result = subprocess.run(
        [sys.executable, "-I", "-m", "orbit", "--help"],
        capture_output=True,
        text=True,
        env=environment,
        cwd=tmp_path,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Usage: orbit [OPTIONS] COMMAND" in result.stdout
