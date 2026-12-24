import ssl
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orbit.agent.external.token_file import TokenFile
from orbit.cli import app
from orbit.cli.joining import ClientFiles, read_credentials, resolve_client_files
from orbit.client import CaUnreadable, ClientCertUnusable, TokenUnreadable, messages
from tests.server_fakes import TOKEN, URL
from tests.tls_certs import Ca, make_client

SECURE_URL = "wss://127.0.0.1:7433/"

runner = CliRunner()


def web_stderr(tmp_path: Path, *args: str) -> tuple[int, str]:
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


def test_a_ws_url_gives_no_ssl_context_even_with_a_ca(tmp_path: Path, token_file: Path) -> None:
    credentials = read_credentials(URL, ClientFiles(token_file, tmp_path / "missing-ca.pem"))
    assert (credentials.token, credentials.ssl_context) == (TOKEN, None)


def test_a_wss_url_builds_an_ssl_context_trusting_the_ca(ca: Ca) -> None:
    credentials = read_credentials(SECURE_URL, ClientFiles(ca=ca.path))
    context = credentials.ssl_context
    assert context is not None
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert [cert["subject"] for cert in context.get_ca_certs()] == [
        ((("commonName", ca.certificate.subject.rfc4514_string().removeprefix("CN=")),),)
    ]


def test_a_wss_url_shows_the_client_certificate(ca: Ca, tmp_path: Path) -> None:
    client = make_client(ca, tmp_path)
    client.key.chmod(0o644)
    with pytest.raises(ClientCertUnusable):
        read_credentials(SECURE_URL, ClientFiles(ca=ca.path, cert=client.cert, key=client.key))


def test_no_token_is_read_without_a_token_file(ca: Ca, tmp_path: Path) -> None:
    client = make_client(ca, tmp_path)
    files = ClientFiles(ca=ca.path, cert=client.cert, key=client.key)
    credentials = read_credentials(SECURE_URL, files)
    assert credentials.token is None and credentials.ssl_context is not None


def test_an_unreadable_token_raises(tmp_path: Path) -> None:
    with pytest.raises(TokenUnreadable):
        read_credentials(URL, ClientFiles(tmp_path / "missing"))


def test_an_unreadable_ca_raises(tmp_path: Path) -> None:
    with pytest.raises(CaUnreadable):
        read_credentials(SECURE_URL, ClientFiles(ca=tmp_path / "missing-ca.pem"))


def test_resolving_files_without_a_token_file_takes_the_default_token(
    config_dir: Path, tmp_path: Path
) -> None:
    files = resolve_client_files(ClientFiles(ca=tmp_path / "ca.pem"), config_dir)
    assert files == ClientFiles(TokenFile(config_dir).path, tmp_path / "ca.pem")


def test_resolving_files_with_a_client_certificate_takes_no_token(
    config_dir: Path, tmp_path: Path
) -> None:
    given = ClientFiles(cert=tmp_path / "cert.pem", key=tmp_path / "key.pem")
    assert resolve_client_files(given, config_dir) == given
