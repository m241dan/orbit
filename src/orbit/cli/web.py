import asyncio
import contextlib
import os
from pathlib import Path

import typer

import orbit.web
from orbit import __version__
from orbit.agent.api import resolve_config_dir
from orbit.cli.errors import exit_on
from orbit.cli.joined import Seeking, find_named_or_local
from orbit.cli.joining import ClientFiles, Joining, check_joining, joining_for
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
from orbit.client import messages
from orbit.web.relay import UpstreamOpener, WebConfig, open_upstream_for, serve_web
from orbit.web.rules import parse_listen

BUILT_ASSETS = Path(orbit.web.__file__).parent / "assets"

NO_SERVE = "No orbit serve is running here; start one, or pass --connect or --remote."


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
    certificate with --cert and --key, as orbit-tui chat does, or else the orbit serve running
    here; it never runs one itself. Ctrl+C stops it.
    """
    host, port = _parse_listen_option(listen)
    served = _check_built_assets(assets or BUILT_ASSETS)
    user_config = resolve_config_dir(config_dir, os.environ)
    seeking = Seeking(
        connect,
        remote,
        ClientFiles(token_file, ca, cert, key),
        messages.LOCAL_TOKEN_REFUSED_JOIN_ONLY,
    )
    found = find_named_or_local(ctx, state, user_config, seeking)
    if found is None:
        typer.echo(NO_SERVE, err=True)
        raise typer.Exit(2)
    joining = joining_for(ctx, found.files, user_config, None)
    config = WebConfig(host, port, served, found.url, frozenset(allow_host or ()), __version__)
    _serve(config, _build_opener(found.url, joining), listen)


def _parse_listen_option(listen: str) -> tuple[str, int]:
    try:
        return parse_listen(listen)
    except ValueError:
        typer.echo(f"--listen takes HOST:PORT, such as 127.0.0.1:8433, not {listen}.", err=True)
        raise typer.Exit(2) from None


def _check_built_assets(assets: Path) -> Path:
    if not (assets / "index.html").is_file():
        typer.echo(
            f"The web app isn't built in {assets}: run npm --prefix web ci and npm --prefix web"
            " run build, or pass --assets.",
            err=True,
        )
        raise typer.Exit(2)
    return assets


def _build_opener(url: str, joining: Joining) -> UpstreamOpener:
    return open_upstream_for(url, joining.token_file, check_joining(url, joining))


def _serve(config: WebConfig, opener: UpstreamOpener, listen: str) -> None:
    def announce(served: str) -> None:
        typer.echo(f"orbit web serving {served} for {config.url}")

    def describe_unlistenable(error: OSError) -> str:
        return f"Can't listen on {listen}: {error.strerror or error}"

    with exit_on(OSError, message=describe_unlistenable), contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve_web(config, opener, announce))
