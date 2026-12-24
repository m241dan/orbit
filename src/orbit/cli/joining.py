import ssl
from dataclasses import dataclass, replace
from pathlib import Path

import typer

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
from orbit.protocol import NewSession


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
class Joining:
    ctx: typer.Context
    token_file: Path | None
    ca: Path | None
    opening: NewSession | None
    cert: Path | None = None
    key: Path | None = None
    repository: str | None = None


def joining_for(
    ctx: typer.Context, files: ClientFiles, config_dir: Path, opening: NewSession | None
) -> Joining:
    """How a frontend joins a control plane showing it ``files``; exits with status 2 if a client
    certificate was given with a token file."""
    joining = Joining(ctx, files.token_path(config_dir), files.ca, opening)
    return _apply_client_cert(joining, files.cert, files.key, files.token_file)


def _apply_client_cert(
    joining: Joining, cert: Path | None, key: Path | None, token_file: Path | None
) -> Joining:
    if cert is None and key is None:
        return joining
    if token_file is not None:
        refuse(
            "--cert and --key show a client certificate rather than the token, so they can't go"
            " with --token-file."
        )
    return replace(joining, token_file=None, cert=cert, key=key)


def joined_client(url: str, joining: Joining) -> WebSocketSession:
    """The session with the control plane at ``url``; exits with status 2 if ``url`` is a ws:// one
    beyond loopback, or the token, the CA or the client certificate can't be read."""
    context = check_joining(url, joining)
    return WebSocketSession(url, joining.token_file, ssl_context=context)


def check_joining(url: str, joining: Joining) -> ssl.SSLContext | None:
    """What verifies the control plane at ``url``, once ``joining`` is checked usable; exits with
    status 2 if ``url`` is a ws:// one beyond loopback, or the token, the CA or the client
    certificate can't be read."""
    with exit_on(TokenUnreadable, CaUnreadable, ClientCertUnusable, PlaintextRefused):
        refuse_plaintext(url)
        if joining.token_file is not None:
            read_token(joining.token_file)
        return build_ssl_context(url, joining)


def build_ssl_context(url: str, joining: Joining) -> ssl.SSLContext | None:
    """What verifies the control plane at ``url``, none for a ``ws://`` URL. Raises
    :class:`CaUnreadable` if the CA can't be read, and :class:`ClientCertUnusable` if the client
    certificate can't be used."""
    if not url.startswith("wss://"):
        return None
    return client_ssl_context(joining.ca, joining.cert, joining.key)
