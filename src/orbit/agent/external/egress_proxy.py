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
from orbit.execution.crew import Crew
from orbit.execution.racing import run_unless

RELAYED_METHODS = ["GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS", "HEAD"]

UNREACHABLE = "The relay couldn't reach its upstream."


def build_timeout() -> httpx.Timeout:
    idle = IDLE_TIMEOUT.total_seconds()
    connect = CONNECT_TIMEOUT.total_seconds()
    return httpx.Timeout(connect=connect, read=idle, write=idle, pool=connect)


class _RelayedResponse(StreamingResponse):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await run_unless(self.stream_response(send), self.listen_for_disconnect(receive))
        finally:
            assert self.background is not None
            await self.background()


def build_egress_app(upstream: Upstream) -> Starlette:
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
    relayed.raw_headers = [
        (name.encode("latin-1"), value.encode("latin-1"))
        for name, value in build_downstream_headers(answer.headers.multi_items())
    ]
    return relayed


def open_listener(listen: Listen) -> socket.socket:
    """A socket bound to ``listen``'s address. Raises :class:`OSError` when it can't be bound."""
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
    config = uvicorn.Config(
        build_egress_app(upstream), log_level="warning", access_log=False, lifespan="on"
    )
    await uvicorn.Server(config).serve(sockets=[sock])


async def serve_gateway(
    relay: socket.socket, upstream: Upstream, proxy: socket.socket | None, allow_file: Path
) -> None:
    async with asyncio.TaskGroup() as group:
        group.create_task(serve_egress(relay, upstream))
        if proxy is not None:
            group.create_task(serve_proxy(proxy, upstream, allow_file))


MAX_REQUEST_HEAD_BYTES = 8192

PIPED_CHUNK = 64 * 1024

FORBIDDEN = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"

BAD_GATEWAY = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"

ESTABLISHED = b"HTTP/1.1 200 Connection Established\r\n\r\n"

Streams = tuple[asyncio.StreamReader, asyncio.StreamWriter]


async def resolve_host(host: str) -> list[str]:
    """The addresses ``host`` resolves to for HTTPS, in the resolver's order. Raises
    :class:`OSError` when it can't be resolved."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, HTTPS_PORT, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


async def open_tcp(address: str, port: int) -> Streams:
    """A TCP connection to ``address`` on ``port``. Raises :class:`OSError` when it can't be
    made."""
    return await asyncio.open_connection(address, port)


@dataclass(frozen=True)
class ProxyNet:
    resolve: Callable[[str], Awaitable[list[str]]] = resolve_host
    connect: Callable[[str, int], Awaitable[Streams]] = open_tcp
    port: int = HTTPS_PORT
    connect_timeout: timedelta = PROXY_CONNECT_TIMEOUT
    idle: timedelta = IDLE_TIMEOUT


class AllowFile:
    """The allowances the runner wrote at ``path``, read again whenever the file changes; the
    last read is kept while the file is unreadable, and none before one was read."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._seen_inode_size_mtime: tuple[int, int, int] | None = None
        self._allowances: GatewayAllowances | None = None

    async def read(self) -> GatewayAllowances | None:
        return await asyncio.to_thread(self._read)

    def _read(self) -> GatewayAllowances | None:
        try:
            status = self._path.stat()
            seen = (status.st_ino, status.st_size, status.st_mtime_ns)
            if seen != self._seen_inode_size_mtime:
                self._allowances = parse_allowances(self._path.read_bytes())
                self._seen_inode_size_mtime = seen
        except OSError, ValueError:
            pass
        return self._allowances


class RefusalReporter:
    """Reports each refused host to ``upstream`` through ``client`` in a task of its own, best
    effort, dropping a report that fails."""

    def __init__(self, client: httpx.AsyncClient, upstream: Upstream) -> None:
        self._client = client
        self._upstream = upstream
        self._reporting = Crew()

    def report(self, token: str, client_address: str, host: str) -> None:
        if not token:
            return
        self._reporting.start(
            self._post(token, RefusalReport(client_address=client_address, host=host))
        )

    async def _post(self, token: str, report: RefusalReport) -> None:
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
        await self._reporting.close()


@dataclass(frozen=True)
class _Proxy:
    allow_file: AllowFile
    reporter: RefusalReporter
    net: ProxyNet = field(default_factory=ProxyNet)


class _OutOfReach(Exception):
    pass


async def serve_proxy(
    sock: socket.socket,
    upstream: Upstream,
    allow_file: Path,
    net: ProxyNet = ProxyNet(),  # noqa: B008 - frozen, so shared safely.
) -> None:
    """Serve the HTTPS proxy on ``sock`` until cancelled, then stop every client's connection
    and refusal report."""
    timeout = httpx.Timeout(CONNECT_TIMEOUT.total_seconds())
    async with httpx.AsyncClient(timeout=timeout) as client:
        reporter = RefusalReporter(client, upstream)
        proxy = _Proxy(AllowFile(allow_file), reporter, net)
        clients = Crew()

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            clients.track()
            await _serve_client(reader, writer, proxy)

        server = await asyncio.start_server(handle, sock=sock, limit=MAX_REQUEST_HEAD_BYTES)
        try:
            await asyncio.Future()
        finally:
            server.close()
            await clients.close()
            await reporter.close()


async def _serve_client(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, proxy: _Proxy
) -> None:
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
    except _OutOfReach:
        await _answer(writer, FORBIDDEN)
        proxy.reporter.report(token, client_address, check.host)
        return
    except OSError, TimeoutError:
        await _answer(writer, BAD_GATEWAY)
        return
    await _answer(writer, ESTABLISHED)
    await _carry_both_ways((reader, writer), upstream, proxy.net.idle)


async def _read_request_line(reader: asyncio.StreamReader, timeout: timedelta) -> str:
    try:
        async with asyncio.timeout(timeout.total_seconds()):
            head = await reader.readuntil(b"\r\n\r\n")
    except TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError:
        return ""
    return head.split(b"\r\n", 1)[0].decode("latin-1")


async def _answer(writer: asyncio.StreamWriter, answer: bytes) -> None:
    writer.write(answer)
    await writer.drain()


async def _open_upstream(net: ProxyNet, host: str, reach: AddressReach) -> Streams:
    timeout = net.connect_timeout.total_seconds()
    async with asyncio.timeout(timeout):
        addresses = await net.resolve(host)
    if not addresses or not all(is_reachable_address(address, reach) for address in addresses):
        raise _OutOfReach(host)
    return await _connect_first(net, addresses)


async def _connect_first(net: ProxyNet, addresses: Sequence[str]) -> Streams:
    for address in addresses[:-1]:
        with contextlib.suppress(OSError, TimeoutError):
            return await _connect(net, address)
    return await _connect(net, addresses[-1])


async def _connect(net: ProxyNet, address: str) -> Streams:
    async with asyncio.timeout(net.connect_timeout.total_seconds()):
        return await net.connect(address, net.port)


async def _carry_both_ways(client: Streams, upstream: Streams, idle: timedelta) -> None:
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
    def __init__(self, idle: timedelta) -> None:
        self._idle = idle.total_seconds()
        self._last = time.monotonic()

    def touch(self) -> None:
        self._last = time.monotonic()

    def measure_left(self) -> float:
        return self._idle - (time.monotonic() - self._last)


async def _pump(
    source: asyncio.StreamReader, sink: asyncio.StreamWriter, activity: _Activity
) -> None:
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
