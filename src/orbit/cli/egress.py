"""orbit egress: the runner's gateway's relay, passing the runs' MCP requests on to orbit
serve."""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Annotated

import typer

from orbit.agent.domain.egress import Listen, Upstream, parse_listen, parse_upstream
from orbit.agent.external.egress_proxy import open_listener, serve_egress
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
        " relayed.",
    ),
]


def start_egress(listen: EgressListenOption, upstream: UpstreamOption) -> None:
    """Relay MCP requests to orbit serve, streaming each answer back as it comes.

    Only requests for the upstream's path go on, with Host set to 127.0.0.1 on its port;
    anything else is answered with 404. Ctrl+C stops it.
    """
    address = _parse_option("--listen", listen, parse_listen, "HOST:PORT, such as 0.0.0.0:8080")
    target = _parse_option(
        "--upstream", upstream, parse_upstream, "an http:// URL with a port and a path"
    )
    _serve(address, target, listen)


def _parse_option[T](option: str, given: str, parse: Callable[[str], T], wanted: str) -> T:
    """What ``parse`` makes of ``given``, the value of ``option``.

    Exits with status 2, saying it takes ``wanted``, if ``parse`` refuses it.
    """
    try:
        return parse(given)
    except ValueError:
        typer.echo(f"{option} takes {wanted}, not {given}.", err=True)
        raise typer.Exit(2) from None


def _serve(listen: Listen, upstream: Upstream, given: str) -> None:
    """Relay from ``listen`` to ``upstream``, saying on stdout where once listening, until
    Ctrl+C.

    Exits with status 2 if it can't listen on ``given``.
    """

    def describe_unlistenable(error: OSError) -> str:
        return f"Can't listen on {given}: {error.strerror or error}"

    with exit_on(OSError, message=describe_unlistenable), contextlib.suppress(KeyboardInterrupt):
        sock = open_listener(listen)
        typer.echo(f"orbit egress relaying {given} to {upstream.url}")
        asyncio.run(serve_egress(sock, upstream))
