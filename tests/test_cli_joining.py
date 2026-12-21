"""Joining a control plane: ``orbit web`` refuses unusable joinings,
saying the same thing."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from orbit.cli import app
from orbit.client import messages
from tests.server_fakes import URL

runner = CliRunner()


def web_stderr(tmp_path: Path, *args: str) -> tuple[int, str]:
    """The exit status and stderr of ``orbit web`` given ``args``."""
    assets = tmp_path / "built"
    assets.mkdir(exist_ok=True)
    (assets / "index.html").write_text("<!doctype html><title>orbit</title>")
    result = runner.invoke(app, ["web", "--assets", str(assets), *args])
    return result.exit_code, result.stderr


@pytest.mark.usefixtures("token_file")
def test_plaintext_beyond_loopback_stops_web(tmp_path: Path) -> None:
    url = "ws://example.com:7433/"
    refused = messages.PLAINTEXT_NOT_LOOPBACK.format(url=url, host="example.com")
    web = web_stderr(tmp_path, "--connect", url)
    assert web == (2, f"{refused}\n")


def test_plaintext_beyond_loopback_is_refused_before_the_token_is_read(tmp_path: Path) -> None:
    url = "ws://example.com:7433/"
    refused = messages.PLAINTEXT_NOT_LOOPBACK.format(url=url, host="example.com")
    missing = tmp_path / "missing"
    web = web_stderr(tmp_path, "--connect", url, "--token-file", str(missing))
    assert web == (2, f"{refused}\n")


def test_an_unreadable_token_stops_web(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    web = web_stderr(tmp_path, "--connect", URL, "--token-file", str(missing))
    assert web[0] == 2
    assert web[1].startswith(f"The token file can't be read. {missing}: ")
