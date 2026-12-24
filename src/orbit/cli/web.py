import asyncio
import contextlib
import functools
import os
from pathlib import Path

import typer

import orbit.web
from orbit import __version__
from orbit.agent.api import resolve_config_dir
from orbit.cli.errors import exit_on, refuse
from orbit.cli.finding import Seeking, Targets, find_control_plane, word_no_serve
from orbit.cli.joining import ClientFiles, read_upstream_context, resolve_client_files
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
from orbit.wording import word_unlistenable

BUILT_ASSETS = Path(orbit.web.__file__).parent / "assets"

NO_SERVE = word_no_serve("orbit web", Targets.LOCAL_OR_NAMED)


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
    found = find_control_plane(ctx, state, user_config, seeking)
    if found is None:
        refuse(NO_SERVE)
    files = resolve_client_files(found.files, user_config)
    config = WebConfig(host, port, served, found.url, frozenset(allow_host or ()), __version__)
    _serve(config, _build_opener(found.url, files), listen)


def _parse_listen_option(listen: str) -> tuple[str, int]:
    try:
        return parse_listen(listen)
    except ValueError:
        refuse(f"--listen takes HOST:PORT, such as 127.0.0.1:8433, not {listen}.")


def _check_built_assets(assets: Path) -> Path:
    if not (assets / "index.html").is_file():
        refuse(
            f"The web app isn't built in {assets}: run npm --prefix web ci and npm --prefix web"
            " run build, or pass --assets."
        )
    return assets


def _build_opener(url: str, files: ClientFiles) -> UpstreamOpener:
    return open_upstream_for(url, files.token_file, read_upstream_context(url, files))


def _serve(config: WebConfig, opener: UpstreamOpener, listen: str) -> None:
    def announce(served: str) -> None:
        typer.echo(f"orbit web serving {served} for {config.url}")

    with (
        exit_on(OSError, message=functools.partial(word_unlistenable, listen)),
        contextlib.suppress(KeyboardInterrupt),
    ):
        asyncio.run(serve_web(config, opener, announce))
