"""orbit egress: the runner's gateway, relaying the runs' MCP requests on to orbit serve and
proxying their HTTPS to the hosts their run network may reach."""

import asyncio
import contextlib
import socket
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from orbit.agent.domain.egress import Listen, Upstream, parse_listen, parse_upstream
from orbit.agent.domain.runner_networks import ALLOW_FILE
from orbit.agent.external.egress_proxy import open_listener, serve_gateway
from orbit.cli.errors import exit_on

EgressListenOption = Annotated[
    str,
    typer.Option(
        "--listen", metavar="HOST:PORT", help="The address to relay from, such as 0.0.0.0:8080."
    ),
]
UpstreamOption = Annotated[
    str,
    typer.Option(
        "--upstream",
        metavar="URL",
        help="The http:// URL to relay to, such as http://orbit:18779/mcp; only its path is"
        " relayed, and the proxy's refusals are reported beside it.",
    ),
]
ProxyListenOption = Annotated[
    str | None,
    typer.Option(
        "--proxy-listen",
        metavar="HOST:PORT",
        help="The address to serve the HTTPS proxy on, such as 0.0.0.0:3128; unset, no proxy.",
    ),
]
AllowFileOption = Annotated[
    Path,
    typer.Option(
        "--allow-file",
        metavar="PATH",
        help="The file the runner writes what the proxy allows each run network into, read"
        " again whenever it changes; until it's there, the proxy refuses everything.",
    ),
]


@dataclass(frozen=True)
class _Listening:
    """The address ``listen`` names, given as ``given``."""

    listen: Listen
    given: str


def start_egress(
    listen: EgressListenOption,
    upstream: UpstreamOption,
    proxy_listen: ProxyListenOption = None,
    allow_file: AllowFileOption = Path(ALLOW_FILE),
) -> None:
    """Relay MCP requests to orbit serve, streaming each answer back as it comes, and, given
    --proxy-listen, proxy the runs' HTTPS CONNECTs to the hosts their run network may reach.

    Only requests for the upstream's path go on, with Host set to 127.0.0.1 on its port;
    anything else is answered with 404. The proxy answers 403 to whatever its allow file
    doesn't allow, reporting the host to orbit serve. Ctrl+C stops it.
    """
    relay = _parse_listening("--listen", listen, "8080")
    target = _parse_option(
        "--upstream", upstream, parse_upstream, "an http:// URL with a port and a path"
    )
    proxy = (
        None if proxy_listen is None else _parse_listening("--proxy-listen", proxy_listen, "3128")
    )
    _serve(relay, target, proxy, allow_file)


def _parse_listening(option: str, given: str, port: str) -> _Listening:
    """The address ``given`` as ``option`` names, whose example takes ``port``.

    Exits with status 2 if it isn't one.
    """
    wanted = f"HOST:PORT, such as 0.0.0.0:{port}"
    return _Listening(_parse_option(option, given, parse_listen, wanted), given)


def _parse_option[T](option: str, given: str, parse: Callable[[str], T], wanted: str) -> T:
    """What ``parse`` makes of ``given``, the value of ``option``.

    Exits with status 2, saying it takes ``wanted``, if ``parse`` refuses it.
    """
    try:
        return parse(given)
    except ValueError:
        typer.echo(f"{option} takes {wanted}, not {given}.", err=True)
        raise typer.Exit(2) from None


def _serve(
    relay: _Listening, upstream: Upstream, proxy: _Listening | None, allow_file: Path
) -> None:
    """Relay from ``relay`` to ``upstream``, and proxy on ``proxy``, if given, as
    ``allow_file`` allows, saying on stdout where once listening, until Ctrl+C.

    Exits with status 2 if it can't listen on either.
    """
    relayed = _open(relay)
    try:
        proxied = None if proxy is None else _open(proxy)
    except typer.Exit:
        relayed.close()
        raise
    typer.echo(f"orbit egress relaying {relay.given} to {upstream.url}")
    if proxy is not None:
        typer.echo(f"orbit egress proxying on {proxy.given} as {allow_file} allows")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve_gateway(relayed, upstream, proxied, allow_file))


def _open(listening: _Listening) -> socket.socket:
    """A socket bound to ``listening``'s address.

    Exits with status 2 if it can't be bound.
    """

    def describe_unlistenable(error: OSError) -> str:
        return f"Can't listen on {listening.given}: {error.strerror or error}"

    with exit_on(OSError, message=describe_unlistenable):
        return open_listener(listening.listen)
