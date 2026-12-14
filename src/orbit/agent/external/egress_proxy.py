"""The gateway's relay, ``orbit egress``: a streaming HTTP reverse proxy from the runs' network
to Orbit's MCP host, as ``orbit.agent.domain.egress`` rules.

Each request for the upstream's path goes on to it over HTTP/1.1 with keep-alive, its body sent
as it comes and the answer's body handed back chunk by chunk as the upstream writes it, so each
event of a server-sent stream arrives when it's sent; the upstream request is closed as soon as
the client goes. It logs nothing of bodies or headers.
"""

import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from orbit.agent.domain.egress import (
    CONNECT_TIMEOUT,
    IDLE_TIMEOUT,
    Listen,
    Upstream,
    build_downstream_headers,
    build_upstream_headers,
)
from orbit.execution.racing import run_unless

RELAYED_METHODS = ["GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS", "HEAD"]
"""The methods the relay passes on."""

UNREACHABLE = "The relay couldn't reach its upstream."
"""The body of the 502 answering a request the upstream couldn't be reached for."""


def build_timeout() -> httpx.Timeout:
    """The relay's timeouts: :data:`CONNECT_TIMEOUT` to connect, :data:`IDLE_TIMEOUT` between
    the bytes read or written, and none on a request as a whole."""
    idle = IDLE_TIMEOUT.total_seconds()
    connect = CONNECT_TIMEOUT.total_seconds()
    return httpx.Timeout(connect=connect, read=idle, write=idle, pool=connect)


class _RelayedResponse(StreamingResponse):
    """An upstream's answer streamed back, stopped and its upstream request closed as soon as
    the client leaves, whether or not a chunk is on its way."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await run_unless(self.stream_response(send), self.listen_for_disconnect(receive))
        finally:
            assert self.background is not None  # Every relayed answer closes its upstream.
            await self.background()


def build_egress_app(upstream: Upstream) -> Starlette:
    """The relay's app, passing requests for ``upstream``'s path to it and answering any other
    with 404, over an HTTP client of its own that lives as long as the app's lifespan."""
    clients: list[httpx.AsyncClient] = []

    @asynccontextmanager
    async def hold_client(app: Starlette) -> AsyncIterator[None]:
        limits = httpx.Limits(max_connections=None, max_keepalive_connections=20)
        async with httpx.AsyncClient(timeout=build_timeout(), limits=limits) as client:
            clients.append(client)
            yield

    async def answer(request: Request) -> Response:
        return await _pass_on(clients[0], request, upstream)

    route = Route(upstream.path, answer, methods=RELAYED_METHODS)
    return Starlette(routes=[route], lifespan=hold_client)


async def _pass_on(client: httpx.AsyncClient, request: Request, upstream: Upstream) -> Response:
    """``upstream``'s answer to ``request``, passed on through ``client``, streamed back; a 502
    when it can't be reached."""
    outgoing = client.build_request(
        request.method,
        upstream.url,
        params=request.url.query,
        headers=build_upstream_headers(request.headers.items(), upstream),
        content=request.stream(),
    )
    try:
        answer = await client.send(outgoing, stream=True)
    except httpx.TransportError:
        return PlainTextResponse(UNREACHABLE, status_code=502)
    relayed = _RelayedResponse(
        answer.aiter_raw(), status_code=answer.status_code, background=BackgroundTask(answer.aclose)
    )
    # Set whole, so a header the upstream repeats, such as Set-Cookie, comes back each time.
    relayed.raw_headers = [
        (name.encode("latin-1"), value.encode("latin-1"))
        for name, value in build_downstream_headers(answer.headers.multi_items())
    ]
    return relayed


def open_listener(listen: Listen) -> socket.socket:
    """A socket bound to ``listen``'s address, ready to serve on.

    Raises ``OSError`` when it can't be bound.
    """
    family = socket.AF_INET6 if ":" in listen.host else socket.AF_INET
    bound = socket.socket(family, socket.SOCK_STREAM)
    try:
        bound.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        bound.bind((listen.host, listen.port))
    except OSError:
        bound.close()
        raise
    return bound


async def serve_egress(sock: socket.socket, upstream: Upstream) -> None:
    """Relay requests arriving on ``sock`` to ``upstream`` until cancelled or stopped by a
    signal, logging no request."""
    config = uvicorn.Config(
        build_egress_app(upstream), log_level="warning", access_log=False, lifespan="on"
    )
    await uvicorn.Server(config).serve(sockets=[sock])
