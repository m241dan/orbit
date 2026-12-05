"""Joining a control plane: ``orbit chat`` and ``orbit web`` refuse the same unusable joinings,
saying the same thing."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from orbit.cli import app
from orbit.client import messages
from tests.server_fakes import URL

runner = CliRunner()


def chat_and_web_stderr(tmp_path: Path, *args: str) -> list[tuple[int, str]]:
    """The exit status and stderr of ``orbit chat`` and of ``orbit web`` given ``args``."""
    assets = tmp_path / "built"
    assets.mkdir(exist_ok=True)
    (assets / "index.html").write_text("<!doctype html><title>orbit</title>")
    commands = [["chat", *args], ["web", "--assets", str(assets), *args]]
    results = [runner.invoke(app, command) for command in commands]
    return [(result.exit_code, result.stderr) for result in results]


@pytest.mark.usefixtures("token_file")
def test_plaintext_beyond_loopback_stops_chat_and_web_alike(tmp_path: Path) -> None:
    url = "ws://example.com:7433/"
    refused = messages.PLAINTEXT_NOT_LOOPBACK.format(url=url, host="example.com")
    chat, web = chat_and_web_stderr(tmp_path, "--connect", url)
    assert chat == web == (2, f"{refused}\n")


def test_plaintext_beyond_loopback_is_refused_before_the_token_is_read(tmp_path: Path) -> None:
    url = "ws://example.com:7433/"
    refused = messages.PLAINTEXT_NOT_LOOPBACK.format(url=url, host="example.com")
    missing = tmp_path / "missing"
    chat, web = chat_and_web_stderr(tmp_path, "--connect", url, "--token-file", str(missing))
    assert chat == web == (2, f"{refused}\n")


def test_an_unreadable_token_stops_chat_and_web_alike(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    chat, web = chat_and_web_stderr(tmp_path, "--connect", URL, "--token-file", str(missing))
    assert chat == web
    assert chat[0] == 2
    assert chat[1].startswith(f"The token file can't be read. {missing}: ")
