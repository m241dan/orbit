import asyncio
import os
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

import typer

from orbit.agent.api import (
    USER_CONFIG_FILE,
    RemoteSettings,
    RunningServer,
    TokenFile,
    read_remotes,
    read_server,
    resolve_state_dir,
    running_server,
)
from orbit.cli.errors import exit_on, read_configured, refuse
from orbit.cli.joining import ClientFiles, read_credentials
from orbit.client import (
    CaUnreadable,
    ClientCertUnusable,
    HandshakeRefused,
    TokenRejected,
    TokenUnreadable,
    accepts,
    messages,
)


class Targets(Enum):
    LOCAL_OR_NAMED = "local or named"
    LOCAL_ONLY = "local only"


def word_no_serve(command: str, targets: Targets) -> str:
    named = ", or pass --connect or --remote" if targets is Targets.LOCAL_OR_NAMED else ""
    return f"{command} found no orbit serve running here; start one with orbit serve{named}."


@dataclass(frozen=True)
class FoundControlPlane:
    url: str
    files: ClientFiles


@dataclass(frozen=True)
class Target:
    url: str
    files: ClientFiles
    flag: str


@dataclass(frozen=True)
class Seeking:
    """Which control plane a command seeks: the one ``connect`` or ``remote`` names, showing it
    ``given``, or else the orbit serve running here, saying ``token_refused`` if it turns the
    token away."""

    connect: str | None
    remote: str | None
    given: ClientFiles
    token_refused: str


def find_control_plane(
    ctx: typer.Context, state: Path | None, config_dir: Path, seeking: Seeking
) -> FoundControlPlane | None:
    """The control plane ``seeking`` names, or else the orbit serve running on the ``state``
    directory; none if it names none and none is running. Exits with status 2 as
    :func:`find_named_control_plane` and :func:`find_local_control_plane` do, or if --state-dir
    was given beside --connect or --remote."""
    target = find_named_control_plane(seeking.connect, seeking.remote, config_dir, seeking.given)
    if target is None:
        local_state = resolve_state_dir(state, os.environ)
        return find_local_control_plane(
            local_state, config_dir, seeking.given, seeking.token_refused
        )
    refuse_state_dir(ctx, target.flag)
    return FoundControlPlane(target.url, target.files)


def find_named_control_plane(
    connect: str | None, remote: str | None, config_dir: Path, given: ClientFiles
) -> Target | None:
    """The control plane --connect or --remote names; ``None`` if neither was given. Exits with
    status 2 if both were given, or the remote isn't configured."""
    if remote is None:
        return None if connect is None else Target(_check_connect_url(connect), given, "--connect")
    if connect is not None:
        refuse("--remote names the control plane to connect to, so it can't go with --connect.")
    configured = _find_remote(config_dir, remote)
    return Target(configured.url, given.fill_from(_find_remote_files(configured)), "--remote")


def _check_connect_url(url: str) -> str:
    if not url.startswith(("ws://", "wss://")):
        refuse(f"--connect takes a wss:// or ws:// URL, not {url}.")
    return url


def _find_remote(config_dir: Path, name: str) -> RemoteSettings:
    remotes = read_configured(lambda: read_remotes(config_dir))
    if name in remotes:
        return remotes[name]
    refuse(_word_unknown_remote(name, sorted(remotes), config_dir / USER_CONFIG_FILE))


def _word_unknown_remote(name: str, configured: list[str], path: Path) -> str:
    if not configured:
        return (
            f"No remote named {name}: none are configured in {path}; add a [remotes.{name}] table."
        )
    return f"No remote named {name} in {path}; the remotes configured are {', '.join(configured)}."


def _find_remote_files(remote: RemoteSettings) -> ClientFiles:
    paths = (remote.token_file, remote.ca, remote.cert, remote.key)
    return ClientFiles(*(None if path is None else Path(path) for path in paths))


def refuse_state_dir(ctx: typer.Context, flag: str) -> None:
    """Exit with status 2 if --state-dir was given beside ``flag``, --connect or --remote."""
    if is_option_given(ctx, "state"):
        refuse(
            f"--state-dir says where a control plane run here keeps its state, so it can't go"
            f" with {flag}."
        )


def is_option_given(ctx: typer.Context, name: str) -> bool:
    source = ctx.get_parameter_source(name)
    return source is not None and source.name != "DEFAULT"


class LocalCertMissing(Exception):
    pass


DEFAULT_FILES = ClientFiles()


def find_local_control_plane(
    state: Path,
    config_dir: Path,
    given: ClientFiles = DEFAULT_FILES,
    token_refused: str = messages.LOCAL_TOKEN_REFUSED_JOIN_ONLY,
) -> FoundControlPlane | None:
    """The orbit serve running on the ``state`` directory, as its run file there says, joined
    with the ``given`` files; none if there's none, or it can't be reached at all. Exits with
    status 2 if the token, the user config, the CA or the client certificate can't be used, the
    control plane turns the token away, saying ``token_refused`` with the token's path, or
    refuses the handshake."""
    refused = token_refused.format(path=given.find_token_path(config_dir))
    with (
        exit_on(TokenRejected, message=lambda _: refused),
        exit_on(
            HandshakeRefused, TokenUnreadable, LocalCertMissing, CaUnreadable, ClientCertUnusable
        ),
    ):
        return read_configured(lambda: find_accepting_control_plane(state, given, config_dir))


def find_accepting_control_plane(
    state: Path, given: ClientFiles, config_dir: Path
) -> FoundControlPlane | None:
    """As :func:`find_local_control_plane` finds it, raising its errors for a frontend that words
    them itself."""
    server = running_server(state)
    if server is None:
        return None
    files = _find_local_files(server, given, config_dir)
    url = server.local_url
    credentials = read_credentials(url, files)
    found = asyncio.run(accepts(url, credentials.token, credentials.ssl_context))
    return FoundControlPlane(url, files) if found else None


def _find_local_files(server: RunningServer, given: ClientFiles, config_dir: Path) -> ClientFiles:
    ca = None if server.tls is None else Path(server.tls.ca)
    if given.identified:
        return given.fill_from(ClientFiles(ca=ca))
    if server.tls is None or not server.tls.mutual:
        return given.fill_from(ClientFiles(TokenFile(config_dir).path, ca))
    return given.fill_from(replace(_find_local_cert(server, config_dir), ca=ca))


def _find_local_cert(server: RunningServer, config_dir: Path) -> ClientFiles:
    settings = read_server(config_dir)
    cert, key = settings.local_client_cert, settings.local_client_key
    if cert is None or key is None:
        path = config_dir / USER_CONFIG_FILE
        raise LocalCertMissing(messages.LOCAL_CLIENT_CERT_MISSING.format(url=server.url, path=path))
    return ClientFiles(cert=Path(cert), key=Path(key))
