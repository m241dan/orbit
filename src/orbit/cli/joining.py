import asyncio
import ssl
from dataclasses import dataclass, replace
from pathlib import Path

import typer

from orbit.agent.api import (
    USER_CONFIG_FILE,
    RemoteSettings,
    RunningServer,
    TokenFile,
    read_remotes,
    read_server,
    running_server,
)
from orbit.cli.errors import exit_on, read_configured
from orbit.client import (
    CaUnreadable,
    ClientCertUnusable,
    PlaintextRefused,
    TokenUnreadable,
    WebSocketSession,
    accepts,
    client_ssl_context,
    messages,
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
class Target:
    url: str
    files: ClientFiles
    flag: str


def named_target(
    connect: str | None, remote: str | None, config_dir: Path, given: ClientFiles
) -> Target | None:
    """The control plane --connect or --remote names; ``None`` if neither was given. Exits with
    status 2 if both were given, or the remote isn't configured."""
    if remote is None:
        return None if connect is None else Target(_check_connect_url(connect), given, "--connect")
    if connect is not None:
        typer.echo(
            "--remote names the control plane to connect to, so it can't go with --connect.",
            err=True,
        )
        raise typer.Exit(2)
    configured = _find_remote(config_dir, remote)
    return Target(configured.url, given.over(_find_remote_files(configured)), "--remote")


def _check_connect_url(url: str) -> str:
    if not url.startswith(("ws://", "wss://")):
        typer.echo(f"--connect takes a wss:// or ws:// URL, not {url}.", err=True)
        raise typer.Exit(2)
    return url


def _find_remote(config_dir: Path, name: str) -> RemoteSettings:
    remotes = read_configured(lambda: read_remotes(config_dir))
    if name in remotes:
        return remotes[name]
    typer.echo(_unknown_remote(name, sorted(remotes), config_dir / USER_CONFIG_FILE), err=True)
    raise typer.Exit(2)


def _unknown_remote(name: str, configured: list[str], path: Path) -> str:
    if not configured:
        return (
            f"No remote named {name}: none are configured in {path}; add a [remotes.{name}] table."
        )
    return f"No remote named {name} in {path}; the remotes configured are {', '.join(configured)}."


def _find_remote_files(remote: RemoteSettings) -> ClientFiles:
    paths = (remote.token_file, remote.ca, remote.cert, remote.key)
    return ClientFiles(*(None if path is None else Path(path) for path in paths))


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
        typer.echo(
            "--cert and --key show a client certificate rather than the token, so they can't go"
            " with --token-file.",
            err=True,
        )
        raise typer.Exit(2)
    return replace(joining, token_file=None, cert=cert, key=key)


def refuse_state_dir(ctx: typer.Context, flag: str) -> None:
    if is_option_given(ctx, "state"):
        typer.echo(
            f"--state-dir says where a control plane run here keeps its state, so it can't go"
            f" with {flag}.",
            err=True,
        )
        raise typer.Exit(2)


def is_option_given(ctx: typer.Context, name: str) -> bool:
    source = ctx.get_parameter_source(name)
    return source is not None and source.name != "DEFAULT"


class LocalCertMissing(Exception):
    pass


@dataclass(frozen=True)
class Discovered:
    url: str
    files: ClientFiles


def discover_control_plane(state: Path, given: ClientFiles, config_dir: Path) -> Discovered | None:
    """The control plane running on the ``state`` directory, as its run file there says; ``None`` if
    there's none, or it can't be reached at all. Raises :class:`TokenUnreadable`,
    :class:`TokenRejected`, :class:`ConfigError`, :class:`LocalCertMissing`, :class:`CaUnreadable`,
    :class:`ClientCertUnusable` or :class:`HandshakeRefused` when the files it would show can't be
    used, or its TLS handshake fails in a way that would fail again."""
    server = running_server(state)
    if server is None:
        return None
    files = _find_local_files(server, given, config_dir)
    url = server.local_url
    context = None if server.tls is None else client_ssl_context(files.ca, files.cert, files.key)
    token = None if files.token_file is None else read_token(files.token_file)
    found = asyncio.run(accepts(url, token, context))
    return Discovered(url, files) if found else None


def _find_local_files(server: RunningServer, given: ClientFiles, config_dir: Path) -> ClientFiles:
    ca = None if server.tls is None else Path(server.tls.ca)
    if given.identified:
        return given.over(ClientFiles(ca=ca))
    if server.tls is None or not server.tls.mutual:
        return given.over(ClientFiles(TokenFile(config_dir).path, ca))
    return given.over(replace(_find_local_cert(server, config_dir), ca=ca))


def _find_local_cert(server: RunningServer, config_dir: Path) -> ClientFiles:
    settings = read_server(config_dir)
    cert, key = settings.local_client_cert, settings.local_client_key
    if cert is None or key is None:
        path = config_dir / USER_CONFIG_FILE
        raise LocalCertMissing(messages.LOCAL_CLIENT_CERT_MISSING.format(url=server.url, path=path))
    return ClientFiles(cert=Path(cert), key=Path(key))


LOCAL_ERRORS = (
    TokenUnreadable,
    LocalCertMissing,
    CaUnreadable,
    ClientCertUnusable,
)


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
