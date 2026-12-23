"""``orbit token ensure``: the token file made when there's none, an existing one kept, the token
never shown."""

import stat
from pathlib import Path

from typer.testing import CliRunner

from orbit.agent.external.token_file import TokenFile
from orbit.cli import app

runner = CliRunner()


def test_ensure_makes_an_owner_only_token_when_there_is_none(tmp_path: Path) -> None:
    result = runner.invoke(app, ["token", "ensure", "--config-dir", str(tmp_path)])

    assert result.exit_code == 0, result.output
    path = tmp_path / "token"
    assert path.read_text().strip()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert f"Made the token in {path}" in result.stdout


def test_ensure_leaves_an_existing_token_as_it_is(tmp_path: Path) -> None:
    old = TokenFile(tmp_path).token()
    result = runner.invoke(app, ["token", "ensure", "--config-dir", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert (tmp_path / "token").read_text().strip() == old
    assert f"Kept the token in {tmp_path / 'token'}" in result.stdout


def test_ensure_never_shows_the_token(tmp_path: Path) -> None:
    made = runner.invoke(app, ["token", "ensure", "--config-dir", str(tmp_path)])
    kept = runner.invoke(app, ["token", "ensure", "--config-dir", str(tmp_path)])

    token = (tmp_path / "token").read_text().strip()
    assert token not in made.output and token not in kept.output


def test_ensure_in_a_directory_others_can_write_stops_with_the_fix(tmp_path: Path) -> None:
    config = tmp_path / "config"
    config.mkdir()
    config.chmod(0o775)
    result = runner.invoke(app, ["token", "ensure", "--config-dir", str(config)])

    assert result.exit_code == 2
    assert f"run chmod 700 {config}" in result.stderr
    assert not (config / "token").exists()
