"""The web relay: its HTTP answers, its Host and Origin checks, and each browser WebSocket carried
to a stand-in control plane on loopback."""

import asyncio
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from websockets.asyncio.client import ClientConnection, connect
from websockets.asyncio.server import ServerConnection, serve
from websockets.http11 import Request, Response
from websockets.typing import Origin

from orbit.client import HandshakeRefused, messages
from orbit.execution.cancelling import stop
from orbit.protocol import UNAUTHORIZED
from orbit.web.closes import (
    HANDSHAKE_REFUSED_CLOSE,
    TOKEN_REFUSED_CLOSE,
    UNREACHABLE_CLOSE,
    UNREACHABLE_REASON,
)
from orbit.web.relay import UpstreamOpener, WebConfig, open_upstream_for, serve_web
from orbit.web.rules import CLOSE_REASON_LIMIT, cut_reason
from tests.waiting import eventually

TOKEN = "s3cret-token"
INDEX = b"<!doctype html><title>orbit</title>"
SCRIPT = b"console.log('orbit')"

Behaviour = Callable[[ServerConnection], Awaitable[None]]


@dataclass
class Plane:
    """A stand-in control plane: its URL, the ``Authorization`` each upgrade showed, and the
    close code each connection ended with."""

    url: str
    shown: list[str | None] = field(default_factory=list)
    closed: list[int | None] = field(default_factory=list)


async def echo(connection: ServerConnection) -> None:
    """Send back every frame, until the connection closes."""
    async for message in connection:
        await connection.send(message)


def closing_with(code: int, reason: str) -> Behaviour:
    """Close each connection at once with ``code`` and ``reason``."""

    async def close(connection: ServerConnection) -> None:
        await connection.close(code, reason)

    return close


async def closing_without_a_code(connection: ServerConnection) -> None:
    """Close each connection with an empty close frame, which names no code."""
    connection.protocol.send_close()
    connection.send_data()


async def dropping(connection: ServerConnection) -> None:
    """Drop each connection without a close frame."""
    connection.transport.abort()


@asynccontextmanager
async def plane(behaviour: Behaviour = echo, status: int | None = None) -> AsyncIterator[Plane]:
    """A stand-in control plane treating each connection with ``behaviour``, or turning each
    upgrade away with ``status`` when it's given."""
    stand_in = Plane("")

    def check(connection: ServerConnection, request: Request) -> Response | None:
        stand_in.shown.append(request.headers.get("Authorization"))
        return None if status is None else connection.respond(status, "No.")

    async def handle(connection: ServerConnection) -> None:
        try:
            await behaviour(connection)
            await connection.wait_closed()
        finally:
            stand_in.closed.append(connection.close_code)

    async with serve(handle, "127.0.0.1", 0, process_request=check, max_size=None) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        stand_in.url = f"ws://127.0.0.1:{port}/"
        yield stand_in


def write_assets(root: Path) -> Path:
    """An assets directory under ``root`` holding the built app, and a secret beside it."""
    assets = root / "assets-root"
    (assets / "assets").mkdir(parents=True)
    (assets / "index.html").write_bytes(INDEX)
    (assets / "assets" / "app-abc.js").write_bytes(SCRIPT)
    (root / "secret").write_text("secret")
    (root / "x").write_text("secret")
    return assets


@asynccontextmanager
async def relay(
    opener: UpstreamOpener,
    assets: Path = Path("/nonexistent"),
    allowed: frozenset[str] = frozenset(),
    host: str = "127.0.0.1",
) -> AsyncIterator[str]:
    """The URL of a relay on ``host``, serving ``assets`` and opening upstreams with
    ``opener``, stopped on leaving."""
    urls: asyncio.Queue[str] = asyncio.Queue()
    config = WebConfig(host, 0, assets, "wss://orbit:7433/", allowed, "1.2.3")
    task = asyncio.create_task(serve_web(config, opener, urls.put_nowait))
    try:
        yield await asyncio.wait_for(urls.get(), 5)
    finally:
        await stop(task)


def port_of(url: str) -> int:
    """The port in the relay's ``url``."""
    return int(url.rstrip("/").rsplit(":", 1)[1])


@dataclass(frozen=True)
class Answer:
    """An HTTP answer: its status, headers, lower-cased, and body."""

    status: int
    headers: dict[str, str]
    body: bytes


async def ask(url: str, lines: list[str]) -> Answer:
    """The relay at ``url``'s answer to a request made of the header ``lines``."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port_of(url))
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())
    await writer.drain()
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    status_line, *header_lines = head.decode().removesuffix("\r\n\r\n").split("\r\n")
    headers = {
        name.lower(): value for name, value in (line.split(": ", 1) for line in header_lines)
    }
    length = int(headers.get("content-length", "0"))
    body = await asyncio.wait_for(reader.readexactly(length), 5)
    writer.close()
    await writer.wait_closed()
    return Answer(int(status_line.split()[1]), headers, body)


async def get(
    url: str, path: str, host: str | None = "localhost:8433", method: str = "GET"
) -> Answer:
    """The relay at ``url``'s answer to ``method`` ``path``, showing ``host``."""
    host_lines = [] if host is None else [f"Host: {host}"]
    return await ask(url, [f"{method} {path} HTTP/1.1", *host_lines])


async def upgrade(url: str, origin: str | None, host: str = "localhost:8433") -> Answer:
    """The relay at ``url``'s answer to a WebSocket upgrade of ``/ws`` from ``origin``."""
    origin_lines = [] if origin is None else [f"Origin: {origin}"]
    return await ask(
        url,
        [
            "GET /ws HTTP/1.1",
            f"Host: {host}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version: 13",
            *origin_lines,
        ],
    )


def opening(stand_in: Plane, token_file: Path) -> UpstreamOpener:
    """The opener of upstreams to ``stand_in``, showing the token in ``token_file``."""
    return open_upstream_for(stand_in.url, token_file, None)


def token_file_in(root: Path, token: str = TOKEN) -> Path:
    """A token file under ``root`` holding ``token``."""
    path = root / "token"
    path.write_text(token)
    return path


async def unreachable(linked: bool) -> ClientConnection | None:
    """Finds no control plane."""
    return None


@asynccontextmanager
async def browser(url: str, path: str = "/ws") -> AsyncIterator[ClientConnection]:
    """A browser's WebSocket to the relay at ``url``, from the relay's own origin."""
    port = port_of(url)
    async with connect(
        f"ws://127.0.0.1:{port}{path}", origin=Origin(f"http://127.0.0.1:{port}"), max_size=None
    ) as websocket:
        yield websocket


async def closing_of(websocket: ClientConnection) -> tuple[int | None, str | None]:
    """The code and reason ``websocket`` was closed with, once it's closed."""
    await asyncio.wait_for(websocket.wait_closed(), 5)
    return websocket.close_code, websocket.close_reason


# The Host and Origin checks.


@pytest.mark.parametrize("host", ["localhost:8433", "127.0.0.1:1", "[::1]:8433"])
async def test_a_loopback_host_is_answered(tmp_path: Path, host: str) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        assert (await get(url, "/", host)).status == 200


@pytest.mark.parametrize("path", ["/", "/ws", "/config.json"])
async def test_another_host_is_forbidden_on_every_path(tmp_path: Path, path: str) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        assert (await get(url, path, "evil.example:8433")).status == 403


async def test_an_allowed_host_is_answered(tmp_path: Path) -> None:
    async with relay(unreachable, write_assets(tmp_path), frozenset({"evil.example"})) as url:
        assert (await get(url, "/", "evil.example")).status == 200


async def test_a_request_without_a_host_is_forbidden(tmp_path: Path) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        assert (await get(url, "/", None)).status == 403


async def test_a_request_with_two_hosts_is_forbidden(tmp_path: Path) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        answer = await ask(url, ["GET / HTTP/1.1", "Host: localhost:8433", "Host: localhost:1"])
        assert answer.status == 403


async def test_an_upgrade_from_the_hosts_own_origin_is_let_through() -> None:
    async with relay(unreachable) as url:
        assert (await upgrade(url, "http://localhost:8433")).status == 101


@pytest.mark.parametrize("origin", ["http://localhost:9999", "http://evil.example", None])
async def test_an_upgrade_from_another_origin_or_none_is_forbidden(origin: str | None) -> None:
    async with relay(unreachable) as url:
        assert (await upgrade(url, origin)).status == 403


# Serving the app.


async def test_the_root_serves_the_index_uncached(tmp_path: Path) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        answer = await get(url, "/")
    assert answer.body == INDEX
    assert answer.headers["content-type"] == "text/html; charset=utf-8"
    assert answer.headers["cache-control"] == "no-cache"
    assert answer.headers["content-length"] == str(len(INDEX))


async def test_a_hashed_asset_is_served_as_javascript_cached_for_good(tmp_path: Path) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        answer = await get(url, "/assets/app-abc.js")
    assert answer.body == SCRIPT
    assert answer.headers["content-type"] == "text/javascript"
    assert answer.headers["cache-control"] == "max-age=31536000, immutable"


@pytest.mark.parametrize(
    "path",
    ["/../secret", "/%2e%2e/secret", "/assets/../../x", "/outside", "/assets", "/missing.js"],
)
async def test_a_path_escaping_the_assets_or_naming_no_file_is_not_found(
    tmp_path: Path, path: str
) -> None:
    assets = write_assets(tmp_path)
    (assets / "outside").symlink_to(tmp_path / "secret")
    async with relay(unreachable, assets) as url:
        answer = await get(url, path)
    assert answer.status == 404
    assert b"secret" not in answer.body


async def test_another_method_is_not_allowed(tmp_path: Path) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        assert (await get(url, "/", method="POST")).status == 405


async def test_the_health_check_passes() -> None:
    async with relay(unreachable) as url:
        answer = await get(url, "/healthz")
    assert (answer.status, answer.body) == (200, b'{"status": "pass"}')
    assert answer.headers["content-type"] == "application/json"


async def test_the_config_names_the_control_plane_and_the_version() -> None:
    async with relay(unreachable) as url:
        answer = await get(url, "/config.json?x=1")
    assert answer.body == b'{"url": "wss://orbit:7433/", "version": "1.2.3"}'
    assert answer.headers["content-type"] == "application/json"


FRAMING_HEADERS = {
    "x-frame-options": "DENY",
    "content-security-policy": "frame-ancestors 'none'; img-src 'self' data:",
    "x-content-type-options": "nosniff",
}


def framing_headers_of(answer: Answer) -> dict[str, str]:
    """The headers of ``answer`` that keep other pages from framing it."""
    return {name: answer.headers[name] for name in FRAMING_HEADERS if name in answer.headers}


@pytest.mark.parametrize(
    "path", ["/", "/assets/app-abc.js", "/healthz", "/config.json", "/missing.js"]
)
async def test_every_answer_refuses_framing_and_sniffing(tmp_path: Path, path: str) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        answer = await get(url, path)
    assert framing_headers_of(answer) == FRAMING_HEADERS


async def test_a_forbidden_host_is_answered_refusing_framing(tmp_path: Path) -> None:
    async with relay(unreachable, write_assets(tmp_path)) as url:
        answer = await get(url, "/", "evil.example:8433")
    assert answer.status == 403
    assert framing_headers_of(answer) == FRAMING_HEADERS


# Listening.


async def test_ready_is_told_the_port_bound_when_any_was_asked() -> None:
    async with relay(unreachable) as url:
        assert url.startswith("http://127.0.0.1:")
        assert port_of(url) != 0


async def test_an_ipv6_host_is_shown_in_brackets() -> None:
    async with relay(unreachable, host="::1") as url:
        assert url == f"http://[::1]:{port_of(url)}/"


async def test_a_port_in_use_raises_the_os_error() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        config = WebConfig(
            "127.0.0.1", taken.getsockname()[1], Path("."), "ws://x/", frozenset(), "1"
        )
        with pytest.raises(OSError):
            await serve_web(config, unreachable, lambda url: None)


# Relaying.


async def test_frames_pass_unchanged_both_ways_however_large(tmp_path: Path) -> None:
    large = "x" * (1024 * 1024 + 1)
    async with (
        plane() as stand_in,
        relay(opening(stand_in, token_file_in(tmp_path))) as url,
        browser(url) as websocket,
    ):
        await websocket.send('{"type": "Hello"}')
        assert await asyncio.wait_for(websocket.recv(), 5) == '{"type": "Hello"}'
        await websocket.send(large)
        assert await asyncio.wait_for(websocket.recv(), 5) == large
    assert stand_in.shown == [f"Bearer {TOKEN}"]


async def test_an_upstream_close_frame_is_passed_to_the_browser(tmp_path: Path) -> None:
    behaviour = closing_with(1001, "orbit serve is shutting down")
    async with (
        plane(behaviour) as stand_in,
        relay(opening(stand_in, token_file_in(tmp_path))) as url,
        browser(url) as websocket,
    ):
        assert await closing_of(websocket) == (1001, "orbit serve is shutting down")


async def test_an_upstream_message_too_big_close_is_passed_on(tmp_path: Path) -> None:
    async with (
        plane(closing_with(1009, "")) as stand_in,
        relay(opening(stand_in, token_file_in(tmp_path))) as url,
        browser(url) as websocket,
    ):
        assert (await closing_of(websocket))[0] == 1009


async def test_an_upstream_dropped_without_a_close_frame_is_unreachable(tmp_path: Path) -> None:
    async with (
        plane(dropping) as stand_in,
        relay(opening(stand_in, token_file_in(tmp_path))) as url,
        browser(url) as websocket,
    ):
        assert await closing_of(websocket) == (UNREACHABLE_CLOSE, UNREACHABLE_REASON)


async def test_an_upstream_close_without_a_code_is_unreachable(tmp_path: Path) -> None:
    async with (
        plane(closing_without_a_code) as stand_in,
        relay(opening(stand_in, token_file_in(tmp_path))) as url,
        browser(url) as websocket,
    ):
        assert await closing_of(websocket) == (UNREACHABLE_CLOSE, UNREACHABLE_REASON)


async def test_the_browser_closing_closes_the_upstream(tmp_path: Path) -> None:
    async with plane() as stand_in, relay(opening(stand_in, token_file_in(tmp_path))) as url:
        async with browser(url) as websocket:
            await websocket.send("ping")
            await asyncio.wait_for(websocket.recv(), 5)
        await eventually(lambda: stand_in.closed == [1000])


async def test_the_browser_dropping_closes_the_upstream(tmp_path: Path) -> None:
    async with plane() as stand_in, relay(opening(stand_in, token_file_in(tmp_path))) as url:
        async with browser(url) as websocket:
            await websocket.send("ping")
            await asyncio.wait_for(websocket.recv(), 5)
            websocket.transport.abort()
        await eventually(lambda: stand_in.closed == [1000])


async def test_a_binary_frame_from_the_browser_closes_both_as_unsupported(tmp_path: Path) -> None:
    async with plane() as stand_in, relay(opening(stand_in, token_file_in(tmp_path))) as url:
        async with browser(url) as websocket:
            await websocket.send(b"\x00\x01")
            assert (await closing_of(websocket))[0] == 1003
        await eventually(lambda: stand_in.closed == [1003])


async def test_cancelling_the_relay_closes_every_pair_and_the_listener(tmp_path: Path) -> None:
    async with plane() as stand_in:
        urls: asyncio.Queue[str] = asyncio.Queue()
        config = WebConfig("127.0.0.1", 0, tmp_path, stand_in.url, frozenset(), "1")
        task = asyncio.create_task(
            serve_web(config, opening(stand_in, token_file_in(tmp_path)), urls.put_nowait)
        )
        url = await asyncio.wait_for(urls.get(), 5)
        async with browser(url) as first, browser(url) as second:
            for websocket in (first, second):
                await websocket.send("ping")
                await asyncio.wait_for(websocket.recv(), 5)
            await stop(task)
            assert (await closing_of(first))[0] == 1001
            assert (await closing_of(second))[0] == 1001
        await eventually(lambda: len(stand_in.closed) == 2)
        with pytest.raises(OSError):
            await asyncio.open_connection("127.0.0.1", port_of(url))


async def test_cancelling_the_relay_while_opening_closes_the_browser() -> None:
    opened = asyncio.Event()

    async def hanging(linked: bool) -> ClientConnection | None:
        opened.set()
        await asyncio.Future()
        return None

    urls: asyncio.Queue[str] = asyncio.Queue()
    config = WebConfig("127.0.0.1", 0, Path("."), "ws://x/", frozenset(), "1")
    task = asyncio.create_task(serve_web(config, hanging, urls.put_nowait))
    url = await asyncio.wait_for(urls.get(), 5)
    async with browser(url) as websocket:
        await asyncio.wait_for(opened.wait(), 5)
        await stop(task)
        assert (await closing_of(websocket))[0] == 1001


# Opening the upstream.


async def test_a_refused_token_closes_the_browser_naming_the_token_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    token_file = Path("token")
    token_file.write_text(TOKEN)
    async with (
        plane(status=UNAUTHORIZED) as stand_in,
        relay(opening(stand_in, token_file)) as url,
        browser(url) as websocket,
    ):
        code, reason = await closing_of(websocket)
    assert code == TOKEN_REFUSED_CLOSE
    assert reason is not None
    assert "It came from token:" in reason
    assert messages.TOKEN_REFUSED.format(path=token_file).startswith(reason.removesuffix("…"))


async def test_a_refused_tokens_reason_is_its_message_cut_to_a_close_frame(
    tmp_path: Path,
) -> None:
    token_file = token_file_in(tmp_path)
    async with (
        plane(status=UNAUTHORIZED) as stand_in,
        relay(open_upstream_for(stand_in.url, token_file, None)) as url,
        browser(url) as websocket,
    ):
        code, reason = await closing_of(websocket)
    message = messages.TOKEN_REFUSED.format(path=token_file)
    assert code == TOKEN_REFUSED_CLOSE
    assert reason is not None
    assert reason == cut_reason(message)
    assert len(reason.encode()) <= CLOSE_REASON_LIMIT
    assert reason.startswith(message.split(". ")[0])


async def test_an_unreadable_token_file_closes_the_browser_as_refused(tmp_path: Path) -> None:
    async with (
        plane() as stand_in,
        relay(opening(stand_in, tmp_path / "missing")) as url,
        browser(url) as websocket,
    ):
        assert (await closing_of(websocket))[0] == TOKEN_REFUSED_CLOSE
    assert stand_in.shown == []


def refusing(message: str) -> UpstreamOpener:
    """An opener refusing every handshake with ``message``."""

    async def refuse(linked: bool) -> ClientConnection | None:
        raise HandshakeRefused(message)

    return refuse


async def test_a_refused_handshake_closes_the_browser_with_its_message() -> None:
    async with relay(refusing("x")) as url, browser(url) as websocket:
        assert await closing_of(websocket) == (HANDSHAKE_REFUSED_CLOSE, "x")


async def test_a_long_reason_is_cut_to_the_close_frames_limit() -> None:
    async with relay(refusing("x" * 300)) as url, browser(url) as websocket:
        _, reason = await closing_of(websocket)
    assert reason is not None
    assert len(reason.encode()) == CLOSE_REASON_LIMIT
    assert reason.endswith("…")


async def test_nothing_listening_closes_the_browser_as_unreachable(tmp_path: Path) -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    opener = open_upstream_for(f"ws://127.0.0.1:{port}/", token_file_in(tmp_path), None)
    async with relay(opener) as url, browser(url) as websocket:
        assert await closing_of(websocket) == (UNREACHABLE_CLOSE, UNREACHABLE_REASON)


@asynccontextmanager
async def closing_unanswered() -> AsyncIterator[str]:
    """The URL of a server on loopback that reads each upgrade and closes the connection without
    answering it, as one serving TLS, or shutting down, does."""

    async def close(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(close, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        yield f"ws://127.0.0.1:{port}/"


async def test_a_server_closing_unanswered_is_refused_unless_the_browser_linked_before(
    tmp_path: Path,
) -> None:
    async with closing_unanswered() as upstream:
        opener = open_upstream_for(upstream, token_file_in(tmp_path), None)
        async with relay(opener) as url:
            async with browser(url) as websocket:
                code, _ = await closing_of(websocket)
            async with browser(url, "/ws?linked=1") as websocket:
                linked_closing = await closing_of(websocket)
    assert code == HANDSHAKE_REFUSED_CLOSE
    assert linked_closing == (UNREACHABLE_CLOSE, UNREACHABLE_REASON)


async def test_the_browser_saying_it_linked_before_reaches_the_opener() -> None:
    linked_seen: list[bool] = []

    async def recording(linked: bool) -> ClientConnection | None:
        linked_seen.append(linked)
        return None

    async with relay(recording) as url:
        for path in ("/ws?linked=1", "/ws", "/ws?x=1&linked=1"):
            async with browser(url, path) as websocket:
                await closing_of(websocket)
    assert linked_seen == [True, False, True]


async def test_the_token_file_is_read_afresh_for_each_connection(tmp_path: Path) -> None:
    token_file = token_file_in(tmp_path)
    async with plane() as stand_in, relay(opening(stand_in, token_file)) as url:
        async with browser(url) as websocket:
            await websocket.send("ping")
            await asyncio.wait_for(websocket.recv(), 5)
        token_file.write_text("rotated-token")
        async with browser(url) as websocket:
            await websocket.send("ping")
            await asyncio.wait_for(websocket.recv(), 5)
    assert stand_in.shown == [f"Bearer {TOKEN}", "Bearer rotated-token"]


async def test_without_a_token_file_no_token_is_shown() -> None:
    async with (
        plane() as stand_in,
        relay(open_upstream_for(stand_in.url, None, None)) as url,
        browser(url) as websocket,
    ):
        await websocket.send("ping")
        assert await asyncio.wait_for(websocket.recv(), 5) == "ping"
    assert stand_in.shown == [None]
