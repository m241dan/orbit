"""orbit web: the web app, its WebSockets relayed to a control plane it joins."""

import asyncio
import contextlib
import os
from pathlib import Path

import typer

import orbit.web
from orbit import __version__
from orbit.agent import resolve_config_dir, resolve_state_dir
from orbit.cli.errors import _configured, _exit_on
from orbit.cli.joining import (
    LOCAL_ERRORS,
    ClientFiles,
    Discovered,
    Joining,
    build_ssl_context,
    discover_control_plane,
    joining_for,
    named_target,
    refuse_state_dir,
)
from orbit.cli.options import (
    AllowHostOption,
    AssetsOption,
    CaOption,
    ClientCertOption,
    ClientKeyOption,
    ConfigDirOption,
    ConnectOption,
    ListenOption,
    RemoteOption,
    StateDirOption,
    TokenFileOption,
)
from orbit.client import (
    CaUnreadable,
    ClientCertUnusable,
    HandshakeRefused,
    PlaintextRefused,
    TokenRejected,
    TokenUnreadable,
    messages,
    read_token,
)
from orbit.client.tls import refuse_plaintext
from orbit.web.relay import UpstreamOpener, WebConfig, open_upstream_for, serve_web
from orbit.web.rules import parse_listen

BUILT_ASSETS = Path(orbit.web.__file__).parent / "assets"
"""Where the web app's build puts the assets orbit web serves by default."""

NO_SERVE = "No orbit serve is running here; start one, or pass --connect or --remote."
"""What orbit web says when it was given no control plane to join and finds none here."""


def start_web(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    ctx: typer.Context,
    listen: ListenOption = "127.0.0.1:8433",
    allow_host: AllowHostOption = None,
    assets: AssetsOption = None,
    connect: ConnectOption = None,
    remote: RemoteOption = None,
    token_file: TokenFileOption = None,
    ca: CaOption = None,
    cert: ClientCertOption = None,
    key: ClientKeyOption = None,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Serve the web app, relaying its WebSockets to a control plane.

    It joins the control plane --connect or --remote names, showing it the token, or the client
    certificate with --cert and --key, as orbit chat does, or else the orbit serve running
    here; it never runs one itself. Ctrl+C stops it.
    """
    user_config = resolve_config_dir(config_dir, os.environ)
    given = ClientFiles(token_file, ca, cert, key)
    target = named_target(connect, remote, user_config, given)
    if target is not None:
        refuse_state_dir(ctx, target.flag)
    host, port = _listen_address(listen)
    served = _built(assets or BUILT_ASSETS)
    found = target or _discovered(resolve_state_dir(state, os.environ), given, user_config)
    joining = joining_for(ctx, found.files, user_config, None)
    config = WebConfig(host, port, served, found.url, frozenset(allow_host or ()), __version__)
    _serve(config, _build_opener(found.url, joining), listen)


def _listen_address(listen: str) -> tuple[str, int]:
    """The host and port --listen, ``listen``, names.

    Exits with status 2 if it names no host and port.
    """
    try:
        return parse_listen(listen)
    except ValueError:
        typer.echo(f"--listen takes HOST:PORT, such as 127.0.0.1:8433, not {listen}.", err=True)
        raise typer.Exit(2) from None


def _built(assets: Path) -> Path:
    """The directory ``assets``, holding the built web app.

    Exits with status 2 if it holds no ``index.html``.
    """
    if not (assets / "index.html").is_file():
        typer.echo(
            f"The web app isn't built in {assets}: run npm --prefix web ci and npm --prefix web"
            " run build, or pass --assets.",
            err=True,
        )
        raise typer.Exit(2)
    return assets


def _discovered(state: Path, given: ClientFiles, config_dir: Path) -> Discovered:
    """The control plane running on the ``state`` directory, shown the files ``given``.

    Exits with status 2 if there's none, the token, the user config, the CA or the client
    certificate can't be used, the control plane turns the token away, or refuses the
    handshake.
    """
    refused = messages.LOCAL_TOKEN_REFUSED_JOIN_ONLY.format(path=given.token_path(config_dir))
    with (
        _exit_on(TokenRejected, message=lambda _: refused),
        _exit_on(HandshakeRefused, *LOCAL_ERRORS),
    ):
        found = _configured(lambda: discover_control_plane(state, given, config_dir))
    if found is None:
        typer.echo(NO_SERVE, err=True)
        raise typer.Exit(2)
    return found


def _build_opener(url: str, joining: Joining) -> UpstreamOpener:
    """The opener of WebSockets to the control plane at ``url``, shown the token or client
    certificate ``joining`` gives, verified by the CA it gives, if any.

    Exits with status 2 if ``url`` is a ws:// one beyond loopback, or the token, the CA or the
    client certificate can't be read.
    """
    with _exit_on(TokenUnreadable, CaUnreadable, ClientCertUnusable, PlaintextRefused):
        refuse_plaintext(url)
        if joining.token_file is not None:
            read_token(joining.token_file)  # The relay reads it again for each connection.
        return open_upstream_for(url, joining.token_file, build_ssl_context(url, joining))


def _serve(config: WebConfig, opener: UpstreamOpener, listen: str) -> None:
    """Serve the web app as ``config`` says, opening upstreams with ``opener``, saying on stdout
    where once listening, until Ctrl+C.

    Exits with status 2 if it can't listen on ``listen``.
    """

    def announce(served: str) -> None:
        typer.echo(f"orbit web serving {served} for {config.url}")

    def describe_unlistenable(error: OSError) -> str:
        return f"Can't listen on {listen}: {error.strerror or error}"

    with _exit_on(OSError, message=describe_unlistenable), contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve_web(config, opener, announce))
