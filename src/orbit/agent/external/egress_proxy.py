"""The gateway, ``orbit egress``: a streaming HTTP reverse proxy from the runs' network to
Orbit's MCP host, and an HTTPS ``CONNECT`` proxy from the runs to the hosts their run network's
list allows, as ``orbit.agent.domain.egress`` rules.

Each request for the upstream's path goes on to it over HTTP/1.1 with keep-alive, its body sent
as it comes and the answer's body handed back chunk by chunk as the upstream writes it, so each
event of a server-sent stream arrives when it's sent; the upstream request is closed as soon as
the client goes. It logs nothing of bodies or headers.

The proxy reads what each run network may reach from the file the runner writes, again whenever
it changes, answers a refused request 403 and reports the refused host to the upstream, best
effort, and pipes an allowed ``CONNECT``'s bytes both ways until either side closes or both are
idle too long. It logs nothing of what it pipes.
"""

import asyncio
import contextlib
import socket
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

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
    HTTPS_PORT,
    IDLE_TIMEOUT,
    PROXY_CONNECT_TIMEOUT,
    REFUSED_PATH,
    AddressReach,
    ConnectRefused,
    GatewayAllowances,
    Listen,
    Upstream,
    build_downstream_headers,
    build_http_url,
    build_upstream_headers,
    check_connect,
    is_reachable_address,
)
from orbit.agent.external.gateway_wire import RefusalReport, parse_allowances
from orbit.execution.cancelling import stop_all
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


async def serve_gateway(
    relay: socket.socket, upstream: Upstream, proxy: socket.socket | None, allow_file: Path
) -> None:
    """Relay requests arriving on ``relay`` to ``upstream``, and, given ``proxy``, serve the
    HTTPS proxy on it, as ``allow_file`` allows, until cancelled; either one failing stops the
    other."""
    async with asyncio.TaskGroup() as group:
        group.create_task(serve_egress(relay, upstream))
        if proxy is not None:
            group.create_task(serve_proxy(proxy, upstream, allow_file))


MAX_HEAD = 8192
"""The most bytes a proxy request's head may hold; a longer one is refused."""

PIPED_CHUNK = 64 * 1024
"""The most bytes the proxy reads from one side at a time."""

FORBIDDEN = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
"""The proxy's answer to a request it refuses."""

BAD_GATEWAY = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
"""The proxy's answer to a ``CONNECT`` whose host it can't resolve or reach."""

ESTABLISHED = b"HTTP/1.1 200 Connection Established\r\n\r\n"
"""The proxy's answer to a ``CONNECT`` it has connected, before it pipes."""

Streams = tuple[asyncio.StreamReader, asyncio.StreamWriter]
"""Both ends of a TCP connection."""


async def resolve_host(host: str) -> list[str]:
    """The addresses ``host`` resolves to for HTTPS, in the order the resolver gives them.

    Raises ``OSError`` when it can't be resolved.
    """
    infos = await asyncio.get_running_loop().getaddrinfo(host, HTTPS_PORT, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


async def open_tcp(address: str, port: int) -> Streams:
    """A TCP connection to ``address`` on ``port``.

    Raises ``OSError`` when it can't be made.
    """
    return await asyncio.open_connection(address, port)


@dataclass(frozen=True)
class ProxyNet:
    """How the proxy reaches out: names resolved by ``resolve``, connections to an address on
    ``port`` opened by ``connect``, waiting ``connect_timeout`` for either, and pipes closed
    once both sides are quiet for ``idle``."""

    resolve: Callable[[str], Awaitable[list[str]]] = resolve_host
    connect: Callable[[str, int], Awaitable[Streams]] = open_tcp
    port: int = HTTPS_PORT
    connect_timeout: timedelta = PROXY_CONNECT_TIMEOUT
    idle: timedelta = IDLE_TIMEOUT


class AllowFile:
    """The allowances the runner wrote at ``path``, read again whenever the file changes; the
    last read kept while it's unreadable, and none before one was read."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._seen: tuple[int, int, int] | None = None  # The file's inode, size and mtime.
        self._allowances: GatewayAllowances | None = None

    async def read(self) -> GatewayAllowances | None:
        """The allowances the file holds now, read off the loop."""
        return await asyncio.to_thread(self._read)

    def _read(self) -> GatewayAllowances | None:
        """The allowances the file holds now, read only if it changed since last read."""
        try:
            status = self._path.stat()
            seen = (status.st_ino, status.st_size, status.st_mtime_ns)
            if seen != self._seen:
                self._allowances = parse_allowances(self._path.read_bytes())
                self._seen = seen
        except OSError, ValueError:
            pass
        return self._allowances


class RefusalReporter:
    """Reports each refused host to ``upstream``'s :data:`REFUSED_PATH` through ``client``, best
    effort, in a task of its own, so no report holds the proxy up; a report that fails is
    dropped."""

    def __init__(self, client: httpx.AsyncClient, upstream: Upstream) -> None:
        self._client = client
        self._upstream = upstream
        self._reporting: set[asyncio.Task[None]] = set()

    def report(self, token: str, client_address: str, host: str) -> None:
        """Report ``host`` refused to ``client_address`` with ``token``; nothing without one."""
        if not token:
            return
        task = asyncio.create_task(
            self._post(token, RefusalReport(client_address=client_address, host=host))
        )
        self._reporting.add(task)
        task.add_done_callback(self._reporting.discard)

    async def _post(self, token: str, report: RefusalReport) -> None:
        """Post ``report`` with ``token``, dropping it if the upstream can't take it."""
        upstream = self._upstream
        url = build_http_url(upstream.host, upstream.port, REFUSED_PATH)
        headers = {
            "authorization": f"Bearer {token}",
            "host": upstream.host_header,
            "content-type": "application/json",
        }
        with contextlib.suppress(httpx.HTTPError):
            await self._client.post(url, content=report.model_dump_json(), headers=headers)

    async def close(self) -> None:
        """Stop every report still on its way."""
        await stop_all(set(self._reporting))


@dataclass(frozen=True)
class _Proxy:
    """What serves the proxy's clients: the ``allow_file``, the ``reporter`` of refusals, and
    the ``net`` it reaches out through."""

    allow_file: AllowFile
    reporter: RefusalReporter
    net: ProxyNet = field(default_factory=ProxyNet)


class _NotPublic(Exception):
    """The host a ``CONNECT`` names resolves to an address that isn't public, nor, for a
    mirror, private."""


async def serve_proxy(
    sock: socket.socket,
    upstream: Upstream,
    allow_file: Path,
    net: ProxyNet = ProxyNet(),  # noqa: B008 - frozen, so shared safely.
) -> None:
    """Serve the HTTPS proxy on ``sock``, as ``allow_file`` allows, reaching out through ``net``
    and reporting refusals to ``upstream``, until cancelled, then stop every client's
    connection and report."""
    timeout = httpx.Timeout(CONNECT_TIMEOUT.total_seconds())
    async with httpx.AsyncClient(timeout=timeout) as client:
        reporter = RefusalReporter(client, upstream)
        proxy = _Proxy(AllowFile(allow_file), reporter, net)
        clients: set[asyncio.Task[None]] = set()

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            task = asyncio.current_task()
            assert task is not None
            clients.add(task)
            try:
                await _serve_client(reader, writer, proxy)
            finally:
                clients.discard(task)

        server = await asyncio.start_server(handle, sock=sock, limit=MAX_HEAD)
        try:
            await asyncio.Future()
        finally:
            server.close()
            await stop_all(set(clients))
            await reporter.close()


async def _serve_client(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, proxy: _Proxy
) -> None:
    """Answer the client on ``reader`` and ``writer`` as ``proxy`` says, then close its
    connection; a connection that breaks ends only itself."""
    try:
        with contextlib.suppress(OSError):
            await _answer_client(reader, writer, proxy)
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


async def _answer_client(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, proxy: _Proxy
) -> None:
    """Carry on the client's ``CONNECT`` if its run network's list allows it and it resolves
    to public addresses alone, or private ones too for a mirror, piping it until either side
    closes; else refuse it with 403, reporting the host, or answer 502 when it can't be resolved
    or reached.

    Raises ``OSError`` when the client's connection breaks.
    """
    client_address = str(writer.get_extra_info("peername")[0])
    request_line = await _read_request_line(reader, proxy.net.connect_timeout)
    allowances = await proxy.allow_file.read()
    check = check_connect(allowances, client_address, request_line)
    token = "" if allowances is None else allowances.report_token
    if isinstance(check, ConnectRefused):
        await _answer(writer, FORBIDDEN)
        if check.host is not None:
            proxy.reporter.report(token, client_address, check.host)
        return
    try:
        upstream = await _open_upstream(proxy.net, check.host, check.reach)
    except _NotPublic:
        await _answer(writer, FORBIDDEN)
        proxy.reporter.report(token, client_address, check.host)
        return
    except OSError, TimeoutError:
        await _answer(writer, BAD_GATEWAY)
        return
    await _answer(writer, ESTABLISHED)
    await _carry_both_ways((reader, writer), upstream, proxy.net.idle)


async def _read_request_line(reader: asyncio.StreamReader, timeout: timedelta) -> str:
    """The first line of the request head the client sends within ``timeout``; empty when it
    sends none, or one longer than :data:`MAX_HEAD`, in time."""
    try:
        async with asyncio.timeout(timeout.total_seconds()):
            head = await reader.readuntil(b"\r\n\r\n")
    except TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError:
        return ""
    return head.split(b"\r\n", 1)[0].decode("latin-1")


async def _answer(writer: asyncio.StreamWriter, answer: bytes) -> None:
    """Send the client ``answer``."""
    writer.write(answer)
    await writer.drain()


async def _open_upstream(net: ProxyNet, host: str, reach: AddressReach) -> Streams:
    """A connection to ``host`` on ``net``'s port, through ``net``, to the first of its
    addresses that takes it, within ``net``'s timeout for each step.

    Raises ``_NotPublic`` when any address it resolves to isn't one ``reach`` allows, and
    ``OSError`` or ``TimeoutError`` when it can't be resolved or reached.
    """
    timeout = net.connect_timeout.total_seconds()
    async with asyncio.timeout(timeout):
        addresses = await net.resolve(host)
    if not addresses or not all(is_reachable_address(address, reach) for address in addresses):
        raise _NotPublic(host)
    return await _connect_first(net, addresses)


async def _connect_first(net: ProxyNet, addresses: Sequence[str]) -> Streams:
    """A connection through ``net`` to the first of ``addresses`` that takes one in time.

    Raises the last address's ``OSError`` or ``TimeoutError`` when none does.
    """
    for address in addresses[:-1]:
        with contextlib.suppress(OSError, TimeoutError):
            return await _connect(net, address)
    return await _connect(net, addresses[-1])


async def _connect(net: ProxyNet, address: str) -> Streams:
    """A connection through ``net`` to ``address``, within its timeout.

    Raises ``OSError`` or ``TimeoutError`` when it can't be made in time.
    """
    async with asyncio.timeout(net.connect_timeout.total_seconds()):
        return await net.connect(address, net.port)


async def _carry_both_ways(client: Streams, upstream: Streams, idle: timedelta) -> None:
    """Pipe bytes between ``client`` and ``upstream`` both ways until either side closes, or
    neither sends anything for ``idle``, then close the upstream."""
    activity = _Activity(idle)
    try:
        await run_unless(
            _pump(client[0], upstream[1], activity), _pump(upstream[0], client[1], activity)
        )
    finally:
        upstream[1].close()
        with contextlib.suppress(OSError):
            await upstream[1].wait_closed()


class _Activity:
    """When a pipe last carried bytes either way, which ends it once that's ``idle`` ago."""

    def __init__(self, idle: timedelta) -> None:
        self._idle = idle.total_seconds()
        self._last = time.monotonic()

    def touch(self) -> None:
        """Note bytes carried now."""
        self._last = time.monotonic()

    def measure_left(self) -> float:
        """The seconds the pipe has left before it's idle too long."""
        return self._idle - (time.monotonic() - self._last)


async def _pump(
    source: asyncio.StreamReader, sink: asyncio.StreamWriter, activity: _Activity
) -> None:
    """Carry what ``source`` sends to ``sink``, noting it on ``activity``, until ``source``
    closes, either breaks, or the pipe is idle too long."""
    with contextlib.suppress(OSError):
        while (remaining := activity.measure_left()) > 0:
            try:
                async with asyncio.timeout(remaining):
                    chunk = await source.read(PIPED_CHUNK)
            except TimeoutError:
                continue
            if not chunk:
                return
            activity.touch()
            sink.write(chunk)
            await sink.drain()
