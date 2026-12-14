"""The gateway's HTTPS proxy, in-process over loopback: names resolved by a stand-in, each
``CONNECT`` it carries on piped to a local echo server, and its refusals reported to a stand-in
for orbit serve."""

import asyncio
import contextlib
import json
import socket
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from ipaddress import IPv4Network
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from orbit.agent.domain.egress import (
    REFUSED_PATH,
    Egress,
    EgressList,
    EgressOpen,
    GatewayAllowances,
    Listen,
    NetworkEgress,
    Upstream,
)
from orbit.agent.external.egress_proxy import (
    AllowFile,
    ProxyNet,
    Streams,
    open_listener,
    open_tcp,
    resolve_host,
    serve_gateway,
    serve_proxy,
)
from orbit.agent.external.gateway_wire import encode_allowances
from tests.waiting import eventually

PUBLIC = "93.184.216.34"
"""An address the proxy takes for public, which the stand-in connects to the echo server."""

ALLOWED = "api.anthropic.com"
TOKEN = "report-token"
LOOPBACK_NETWORK = IPv4Network("127.0.0.0/8")
"""The run network the tests' clients, on loopback, are on."""


def bind_loopback() -> socket.socket:
    return open_listener(Listen("127.0.0.1", 0))


def accepts(port: int) -> bool:
    """Whether something accepts connections on ``port``, on loopback."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True


async def started(task: asyncio.Task[None], sock: socket.socket) -> int:
    """The port ``sock`` is bound to, once ``task`` accepts connections on it."""
    port: int = sock.getsockname()[1]
    await eventually(lambda: task.done() or accepts(port))
    return port


async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Send back what's sent, until the client closes."""
    while chunk := await reader.read(1024):
        writer.write(chunk)
        await writer.drain()
    writer.close()


@asynccontextmanager
async def echoing() -> AsyncIterator[int]:
    """The port of an echo server on loopback, serving until the block ends."""
    server = await asyncio.start_server(echo, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()


@dataclass
class Reports:
    """Stands in for orbit serve: notes each refusal report posted to it, with its
    ``Authorization``."""

    posted: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    async def take(self, request: Request) -> Response:
        body = json.loads(await request.body())
        self.posted.append((request.headers.get("authorization", ""), body))
        return Response(status_code=204)


@asynccontextmanager
async def taking_reports(reports: Reports) -> AsyncIterator[int]:
    """The port of a stand-in for orbit serve taking ``reports``, until the block ends."""
    sock = bind_loopback()
    app = Starlette(routes=[Route(REFUSED_PATH, reports.take, methods=["POST"])])
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        await eventually(lambda: server.started)
        yield sock.getsockname()[1]
    finally:
        server.should_exit = True
        await task


def make_net(
    echo_port: int, names: Mapping[str, list[str]], idle: timedelta = timedelta(minutes=31)
) -> ProxyNet:
    """A proxy net resolving ``names`` as given, connecting every public address to the echo
    server at ``echo_port``, and refusing to connect to any other."""

    async def resolve(host: str) -> list[str]:
        if host not in names:
            raise OSError(f"no such host {host}")
        return names[host]

    async def connect(address: str, port: int) -> Streams:
        assert port == 443
        if address != PUBLIC:
            raise OSError(f"unreachable {address}")
        return await asyncio.open_connection("127.0.0.1", echo_port)

    return ProxyNet(resolve, connect, idle=idle)


def write_allowances(path: Path, egress: Egress, network: IPv4Network = LOOPBACK_NETWORK) -> None:
    allowances = GatewayAllowances(TOKEN, (NetworkEgress(network, "w1", egress),))
    path.write_bytes(encode_allowances(allowances))


@dataclass(frozen=True)
class Proxy:
    """A proxy serving on ``port``, reading ``allow_file``, reporting to ``reports``."""

    port: int
    allow_file: Path
    reports: Reports


@asynccontextmanager
async def proxying(
    tmp_path: Path, names: Mapping[str, list[str]], idle: timedelta = timedelta(minutes=31)
) -> AsyncIterator[Proxy]:
    """A proxy before an echo server and a stand-in for orbit serve, allowing
    :data:`ALLOWED` to loopback clients, serving until the block ends."""
    reports = Reports()
    allow_file = tmp_path / "allow.json"
    write_allowances(allow_file, EgressList(frozenset({ALLOWED})))
    async with echoing() as echo_port, taking_reports(reports) as report_port:
        sock = bind_loopback()
        upstream = Upstream("127.0.0.1", report_port, "/mcp")
        net = make_net(echo_port, names, idle)
        task = asyncio.create_task(serve_proxy(sock, upstream, allow_file, net))
        try:
            yield Proxy(await started(task, sock), allow_file, reports)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def ask(port: int, request: bytes) -> tuple[bytes, Streams]:
    """The status line of the proxy at ``port``'s answer to ``request``, and the connection."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    async with asyncio.timeout(5):
        head = await reader.readuntil(b"\r\n\r\n")
    return head.split(b"\r\n", 1)[0], (reader, writer)


def connect_to(host: str, port: int = 443) -> bytes:
    return f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()


async def closed(streams: Streams) -> bytes:
    """What's left to read before the connection ``streams`` ends, once the client has said
    it's done."""
    with contextlib.suppress(OSError):
        streams[1].write_eof()
    async with asyncio.timeout(5):
        rest = await streams[0].read()
    streams[1].close()
    return rest


async def test_an_allowed_connect_is_piped_to_its_host(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: [PUBLIC]}) as proxy:
        status, (reader, writer) = await ask(proxy.port, connect_to(ALLOWED))
        writer.write(b"hello")
        await writer.drain()
        async with asyncio.timeout(5):
            echoed = await reader.readexactly(5)
        rest = await closed((reader, writer))

    assert status == b"HTTP/1.1 200 Connection Established"
    assert (echoed, rest) == (b"hello", b"")
    assert proxy.reports.posted == []


async def test_a_host_off_the_list_is_refused_and_reported(tmp_path: Path) -> None:
    async with proxying(tmp_path, {"evil.example": [PUBLIC]}) as proxy:
        status, streams = await ask(proxy.port, connect_to("evil.example"))
        await closed(streams)
        await eventually(lambda: proxy.reports.posted)

    assert status == b"HTTP/1.1 403 Forbidden"
    assert proxy.reports.posted == [
        (f"Bearer {TOKEN}", {"client_address": "127.0.0.1", "host": "evil.example"})
    ]


async def test_a_connect_to_another_port_is_refused_unreported(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: [PUBLIC]}) as proxy:
        status, streams = await ask(proxy.port, connect_to(ALLOWED, 22))
        await closed(streams)

    assert status == b"HTTP/1.1 403 Forbidden"
    assert proxy.reports.posted == []


async def test_a_plain_http_request_is_refused(tmp_path: Path) -> None:
    request = b"GET http://api.anthropic.com/ HTTP/1.1\r\nHost: api.anthropic.com\r\n\r\n"
    async with proxying(tmp_path, {ALLOWED: [PUBLIC]}) as proxy:
        status, streams = await ask(proxy.port, request)
        await closed(streams)

    assert status == b"HTTP/1.1 403 Forbidden"


async def test_an_open_run_network_reaches_any_public_host(tmp_path: Path) -> None:
    async with proxying(tmp_path, {"anything.example": [PUBLIC]}) as proxy:
        write_allowances(proxy.allow_file, EgressOpen())
        status, streams = await ask(proxy.port, connect_to("anything.example"))
        await closed(streams)

    assert status == b"HTTP/1.1 200 Connection Established"


async def test_a_name_resolving_to_loopback_is_refused_and_reported(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: [PUBLIC, "127.0.0.1"]}) as proxy:
        status, streams = await ask(proxy.port, connect_to(ALLOWED))
        await closed(streams)
        await eventually(lambda: proxy.reports.posted)

    assert status == b"HTTP/1.1 403 Forbidden"
    assert [body["host"] for _, body in proxy.reports.posted] == [ALLOWED]


async def test_a_name_resolving_to_nothing_is_refused(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: []}) as proxy:
        status, streams = await ask(proxy.port, connect_to(ALLOWED))
        await closed(streams)

    assert status == b"HTTP/1.1 403 Forbidden"


async def test_a_client_on_no_run_network_is_refused(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: [PUBLIC]}) as proxy:
        write_allowances(proxy.allow_file, EgressOpen(), IPv4Network("10.213.9.0/24"))
        status, streams = await ask(proxy.port, connect_to(ALLOWED))
        await closed(streams)
        await eventually(lambda: proxy.reports.posted)

    assert status == b"HTTP/1.1 403 Forbidden"
    assert [body["client_address"] for _, body in proxy.reports.posted] == ["127.0.0.1"]


async def test_a_changed_allow_file_reaches_the_running_proxy(tmp_path: Path) -> None:
    async with proxying(tmp_path, {"new.example": [PUBLIC]}) as proxy:
        before, streams = await ask(proxy.port, connect_to("new.example"))
        await closed(streams)
        write_allowances(proxy.allow_file, EgressList(frozenset({ALLOWED, "new.example"})))
        after, streams = await ask(proxy.port, connect_to("new.example"))
        await closed(streams)

    assert (before, after) == (b"HTTP/1.1 403 Forbidden", b"HTTP/1.1 200 Connection Established")


async def test_a_host_that_cant_be_resolved_or_reached_is_a_bad_gateway(tmp_path: Path) -> None:
    async with proxying(tmp_path, {"unreachable.example": ["1.1.1.1"]}) as proxy:
        write_allowances(proxy.allow_file, EgressOpen())
        unresolved, streams = await ask(proxy.port, connect_to("unknown.example"))
        await closed(streams)
        unreached, streams = await ask(proxy.port, connect_to("unreachable.example"))
        await closed(streams)

    assert unresolved == unreached == b"HTTP/1.1 502 Bad Gateway"
    assert proxy.reports.posted == []


async def test_the_next_address_is_tried_when_one_cant_be_reached(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: ["1.1.1.1", PUBLIC]}) as proxy:
        status, streams = await ask(proxy.port, connect_to(ALLOWED))
        await closed(streams)

    assert status == b"HTTP/1.1 200 Connection Established"


async def test_a_pipe_idle_too_long_is_closed(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: [PUBLIC]}, idle=timedelta(seconds=0.2)) as proxy:
        status, (reader, writer) = await ask(proxy.port, connect_to(ALLOWED))
        async with asyncio.timeout(5):
            rest = await reader.read()
        writer.close()

    assert (status, rest) == (b"HTTP/1.1 200 Connection Established", b"")


async def test_a_client_that_sends_no_head_is_refused(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: [PUBLIC]}) as proxy:
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n")
        writer.write_eof()
        rest = await closed((reader, writer))

    assert rest.startswith(b"HTTP/1.1 403 Forbidden")


async def test_without_an_allow_file_everything_is_refused_unreported(tmp_path: Path) -> None:
    async with proxying(tmp_path, {ALLOWED: [PUBLIC]}) as proxy:
        proxy.allow_file.unlink()
        fresh = tmp_path / "fresh"
        fresh.mkdir()
        sock = bind_loopback()
        task = asyncio.create_task(
            serve_proxy(sock, Upstream("127.0.0.1", 1, "/mcp"), fresh / "none.json")
        )
        status, streams = await ask(await started(task, sock), connect_to(ALLOWED))
        await closed(streams)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    assert status == b"HTTP/1.1 403 Forbidden"


async def test_a_report_orbit_cant_take_is_dropped(tmp_path: Path) -> None:
    allow_file = tmp_path / "allow.json"
    write_allowances(allow_file, EgressList(frozenset({ALLOWED})))
    closed_port = bind_loopback()
    port = closed_port.getsockname()[1]
    closed_port.close()
    sock = bind_loopback()
    task = asyncio.create_task(serve_proxy(sock, Upstream("127.0.0.1", port, "/mcp"), allow_file))
    try:
        status, streams = await ask(await started(task, sock), connect_to("evil.example"))
        await closed(streams)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    assert status == b"HTTP/1.1 403 Forbidden"


async def test_an_unreadable_allow_file_keeps_the_last_allowances(tmp_path: Path) -> None:
    path = tmp_path / "allow.json"
    write_allowances(path, EgressOpen())
    allow_file = AllowFile(path)
    first = await allow_file.read()

    path.write_text("{")
    second = await allow_file.read()

    assert first is not None
    assert second == first


async def test_names_resolve_and_connections_open_through_the_system(tmp_path: Path) -> None:
    async with echoing() as port:
        reader, writer = await open_tcp("127.0.0.1", port)
        writer.write(b"hi")
        echoed = await reader.readexactly(2)
        writer.close()

    assert await resolve_host("127.0.0.1") == ["127.0.0.1"]
    assert echoed == b"hi"


async def test_the_gateway_serves_its_relay_and_its_proxy_together(tmp_path: Path) -> None:
    relay = bind_loopback()
    proxy = bind_loopback()
    allow_file = tmp_path / "allow.json"
    upstream = Upstream("127.0.0.1", 1, "/mcp")
    task = asyncio.create_task(serve_gateway(relay, upstream, proxy, allow_file))
    try:
        status, streams = await ask(await started(task, proxy), connect_to(ALLOWED))
        await closed(streams)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    assert status == b"HTTP/1.1 403 Forbidden"


async def test_the_gateway_without_a_proxy_serves_its_relay_alone(tmp_path: Path) -> None:
    relay = bind_loopback()
    upstream = Upstream("127.0.0.1", 1, "/mcp")
    task = asyncio.create_task(serve_gateway(relay, upstream, None, tmp_path / "allow.json"))
    try:
        await started(task, relay)
        assert not task.done()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
