import ssl
from dataclasses import dataclass, replace
from pathlib import Path

from orbit.agent.api import TokenFile
from orbit.cli.errors import exit_on, refuse
from orbit.client import (
    CaUnreadable,
    ClientCertUnusable,
    PlaintextRefused,
    TokenUnreadable,
    WebSocketSession,
    client_ssl_context,
    read_token,
)
from orbit.client.tls import refuse_plaintext


@dataclass(frozen=True)
class ClientFiles:
    token_file: Path | None = None
    ca: Path | None = None
    cert: Path | None = None
    key: Path | None = None

    def over(self, configured: ClientFiles) -> ClientFiles:
        return replace(self if self.identified else configured, ca=self.ca or configured.ca)

    @property
    def identified(self) -> bool:
        return (self.token_file, self.cert, self.key) != (None, None, None)

    def token_path(self, config_dir: Path) -> Path:
        return self.token_file or TokenFile(config_dir).path


@dataclass(frozen=True)
class Credentials:
    token: str | None
    ssl_context: ssl.SSLContext | None


def resolve_client_files(files: ClientFiles, config_dir: Path) -> ClientFiles:
    """The files a frontend shows a control plane given ``files``: the token at its default path
    in ``config_dir`` unless named, or none beside a client certificate; exits with status 2 if a
    client certificate was given with a token file."""
    if files.cert is None and files.key is None:
        return replace(files, token_file=files.token_path(config_dir))
    if files.token_file is not None:
        refuse(
            "--cert and --key show a client certificate rather than the token, so they can't go"
            " with --token-file."
        )
    return files


def joined_client(url: str, files: ClientFiles) -> WebSocketSession:
    """The session with the control plane at ``url``; exits with status 2 if ``url`` is a ws:// one
    beyond loopback, or the token, the CA or the client certificate can't be read."""
    context = check_joining(url, files)
    return WebSocketSession(url, files.token_file, ssl_context=context)


def check_joining(url: str, files: ClientFiles) -> ssl.SSLContext | None:
    """What verifies the control plane at ``url``, once ``files`` are checked usable; exits with
    status 2 if ``url`` is a ws:// one beyond loopback, or the token, the CA or the client
    certificate can't be read."""
    with exit_on(TokenUnreadable, CaUnreadable, ClientCertUnusable, PlaintextRefused):
        refuse_plaintext(url)
        return read_credentials(url, files).ssl_context


def read_credentials(url: str, files: ClientFiles) -> Credentials:
    """The token in ``files``' token file, if one is named, and what verifies the control plane at
    ``url``, none for a ``ws://`` URL. Raises :class:`TokenUnreadable` if the token can't be read,
    :class:`CaUnreadable` if the CA can't be read, and :class:`ClientCertUnusable` if the client
    certificate can't be used."""
    token = None if files.token_file is None else read_token(files.token_file)
    return Credentials(token, _build_ssl_context(url, files))


def _build_ssl_context(url: str, files: ClientFiles) -> ssl.SSLContext | None:
    if not url.startswith("wss://"):
        return None
    return client_ssl_context(files.ca, files.cert, files.key)
