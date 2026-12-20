"""The CLI's help: every command, and each command's options, listed."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orbit.cli import app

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
        ([], ("chat", "serve", "status", "init", "config", "version", "db", "token", "certs")),
        (
            ["chat"],
            (*_BACKEND, *_CHAT),
        ),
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


@pytest.mark.parametrize(
    "args",
    [
        ["chat", "--worktree"],
        ["chat", "--no-worktree"],
        ["serve", "--no-worktree"],
        ["overview", "--no-commit"],
    ],
)
def test_the_flags_that_ran_agents_in_the_working_tree_are_gone(args: list[str]) -> None:
    result = runner.invoke(app, args)

    assert result.exit_code == 2
    assert f"No such option: {args[1]}" in result.stderr


def test_serve_help_leaves_out_the_flags_only_chat_takes() -> None:
    result = runner.invoke(app, ["serve", "--help"], env={"COLUMNS": "200"})

    for name in _CHAT:
        assert name not in result.output


def test_the_model_option_lists_claudes_aliases_from_the_packages_table() -> None:
    result = runner.invoke(app, ["chat", "--help"], env={"COLUMNS": "200"})

    assert "fable, opus, sonnet, haiku" in " ".join(result.output.split())


def test_init_help_describes_force_for_the_user_config_as_well_as_the_projects() -> None:
    result = runner.invoke(app, ["init", "--help"], env={"COLUMNS": "200"})

    text = " ".join(result.output.replace("│", " ").split())
    assert "Replace an existing .orbit/config.toml, or with --user your own config.toml," in text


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
