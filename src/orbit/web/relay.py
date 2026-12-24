import asyncio
import json
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from http import HTTPStatus
from pathlib import Path
from typing import assert_never

from websockets.asyncio.client import ClientConnection
from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.frames import CloseCode
from websockets.http11 import Request, Response
from websockets.protocol import State

from orbit.client import HandshakeRefused, TokenRejected, TokenUnreadable, messages, read_token
from orbit.client.session import PING_INTERVAL
from orbit.client.upgrade import open_connection
from orbit.execution.binding import strip_bind_address
from orbit.execution.cancelling import stop_all
from orbit.execution.crew import Crew
from orbit.protocol.transport import wrap_host
from orbit.web.rules import (
    CONTENT_SECURITY_POLICY,
    CONTENT_TYPE_OPTIONS,
    FRAME_OPTIONS,
    Asset,
    Config,
    Forbidden,
    HandshakeRefusal,
    Health,
    MethodNotAllowed,
    NotFound,
    RequestDecision,
    RequestHeaders,
    TokenRefusal,
    Unreachable,
    Upgrade,
    choose_browser_close,
    choose_refusal_close,
    decide_request,
    pick_cache_control,
    pick_content_type,
)


@dataclass(frozen=True)
class WebConfig:
    host: str
    port: int
    assets: Path
    url: str
    allowed_hosts: frozenset[str]
    version: str


UpstreamOpener = Callable[[bool], Awaitable[ClientConnection | None]]
"""Opens a WebSocket to the control plane, given whether a connection was made before; none when it
can't be reached. Raises :class:`TokenRejected` or :class:`TokenUnreadable` if the token won't
do, and :class:`HandshakeRefused` if the connection can't be made safely."""


class _Ended(Enum):
    BROWSER = "browser"
    UPSTREAM = "upstream"
    BINARY = "binary"


def open_upstream_for(
    url: str, token_file: Path | None, ssl_context: ssl.SSLContext | None
) -> UpstreamOpener:
    """The opener of WebSockets to the control plane at ``url``, showing the token read afresh from
    ``token_file`` on each, or else the client certificate in ``ssl_context``."""

    async def open_upstream(linked: bool) -> ClientConnection | None:
        token = None if token_file is None else read_token(token_file)
        try:
            return await open_connection(
                url,
                token,
                ssl_context,
                linked=linked,
                ping_interval=PING_INTERVAL.total_seconds(),
                ping_timeout=PING_INTERVAL.total_seconds(),
                max_size=None,
            )
        except TokenRejected:
            raise TokenRejected(messages.TOKEN_REFUSED.format(path=token_file)) from None

    return open_upstream


async def serve_web(
    config: WebConfig, open_upstream: UpstreamOpener, ready: Callable[[str], None]
) -> None:
    """Serve the web app and relay its WebSockets, telling ``ready`` the URL served; runs until
    cancelled, then closes every relayed pair and the listener. Raises :class:`OSError` if it
    can't listen."""
    pairs = Crew()

    async def handle(browser: ServerConnection) -> None:
        pairs.track()
        await _carry_browser(browser, config, open_upstream)

    async def answer(connection: ServerConnection, request: Request) -> Response | None:
        return await _answer(config, request)

    try:
        server = await serve(
            handle, config.host, config.port, process_request=answer, max_size=None
        )
    except OSError as error:
        raise strip_bind_address(error) from None
    async with server:
        port = next(iter(server.sockets)).getsockname()[1]
        ready(_build_served_url(config.host, port))
        try:
            await asyncio.Future()
        finally:
            await pairs.close()


def _build_served_url(host: str, port: int) -> str:
    return f"http://{wrap_host(host)}:{port}/"


async def _answer(config: WebConfig, request: Request) -> Response | None:
    match _decide(config, request):
        case Upgrade():
            return None
        case Asset(relative):
            return await _serve_asset(config.assets, relative)
        case NotFound():
            return _answer_status(HTTPStatus.NOT_FOUND)
        case plain:
            return _answer_plain(config, plain)


def _answer_plain(
    config: WebConfig, decision: Forbidden | Health | Config | MethodNotAllowed
) -> Response:
    match decision:
        case Forbidden():
            return _answer_status(HTTPStatus.FORBIDDEN)
        case Health():
            return _answer_json({"status": "pass"})
        case Config():
            return _answer_json({"url": config.url, "version": config.version})
        case MethodNotAllowed():
            return _answer_status(HTTPStatus.METHOD_NOT_ALLOWED)
        case _:
            assert_never(decision)


def _decide(config: WebConfig, request: Request) -> RequestDecision:
    headers = RequestHeaders(
        host=_read_single_header(request.headers, "Host"),
        origin=_read_single_header(request.headers, "Origin"),
    )
    return decide_request(request.method, request.path, headers, config.allowed_hosts)


def _read_single_header(headers: Headers, name: str) -> str | None:
    values = headers.get_all(name)
    return values[0] if len(values) == 1 else None


async def _serve_asset(assets: Path, relative: str) -> Response:
    body = await asyncio.to_thread(_read_asset, assets, relative)
    if body is None:
        return _answer_status(HTTPStatus.NOT_FOUND)
    return _build_response(
        HTTPStatus.OK,
        body,
        [
            ("Content-Type", pick_content_type(relative)),
            ("Cache-Control", pick_cache_control(relative)),
        ],
    )


def _read_asset(assets: Path, relative: str) -> bytes | None:
    root = assets.resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        return None
    try:
        return target.read_bytes()
    except OSError:
        return None


def _answer_json(value: dict[str, str]) -> Response:
    body = json.dumps(value).encode()
    return _build_response(HTTPStatus.OK, body, [("Content-Type", "application/json")])


def _answer_status(status: HTTPStatus) -> Response:
    body = f"{status.phrase}\n".encode()
    return _build_response(status, body, [("Content-Type", "text/plain; charset=utf-8")])


def _build_response(status: HTTPStatus, body: bytes, headers: list[tuple[str, str]]) -> Response:
    return Response(
        status.value,
        status.phrase,
        Headers(
            [
                *headers,
                ("Content-Length", str(len(body))),
                ("X-Frame-Options", FRAME_OPTIONS),
                ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
                ("X-Content-Type-Options", CONTENT_TYPE_OPTIONS),
            ]
        ),
        body,
    )


async def _carry_browser(
    browser: ServerConnection, config: WebConfig, open_upstream: UpstreamOpener
) -> None:
    request = browser.request
    assert request is not None
    decision = _decide(config, request)
    linked = isinstance(decision, Upgrade) and decision.linked
    try:
        opened = await _open_upstream(linked, open_upstream)
        if isinstance(opened, ClientConnection):
            await _carry_frames(browser, opened)
        else:
            await browser.close(*opened)
    except asyncio.CancelledError:
        await browser.close(CloseCode.GOING_AWAY)
        raise


async def _open_upstream(
    linked: bool, open_upstream: UpstreamOpener
) -> ClientConnection | tuple[int, str]:
    try:
        upstream = await open_upstream(linked)
    except (TokenRejected, TokenUnreadable) as error:
        return choose_refusal_close(TokenRefusal(str(error)))
    except HandshakeRefused as error:
        return choose_refusal_close(HandshakeRefusal(str(error)))
    return choose_refusal_close(Unreachable()) if upstream is None else upstream


async def _carry_frames(browser: ServerConnection, upstream: ClientConnection) -> None:
    try:
        ended = await _copy_both(browser, upstream)
        if ended is _Ended.BINARY:
            await browser.close(CloseCode.UNSUPPORTED_DATA)
            await upstream.close(CloseCode.UNSUPPORTED_DATA)
        elif ended is _Ended.UPSTREAM:
            await browser.close(*choose_browser_close(_read_close(upstream)))
        else:
            await upstream.close(CloseCode.NORMAL_CLOSURE)
    finally:
        await upstream.close()


async def _copy_both(browser: ServerConnection, upstream: ClientConnection) -> _Ended:
    to_upstream = asyncio.create_task(_copy_to_upstream(browser, upstream))
    to_browser = asyncio.create_task(_copy_to_browser(upstream, browser))
    try:
        done, _ = await asyncio.wait({to_upstream, to_browser}, return_when=asyncio.FIRST_COMPLETED)
        binary = to_upstream in done and to_upstream.result() is _Ended.BINARY
    finally:
        await stop_all((to_upstream, to_browser))
    if binary:
        return _Ended.BINARY
    return _Ended.BROWSER if upstream.state is State.OPEN else _Ended.UPSTREAM


async def _copy_to_upstream(browser: ServerConnection, upstream: ClientConnection) -> _Ended:
    try:
        async for message in browser:
            if isinstance(message, bytes):
                return _Ended.BINARY
            await upstream.send(message)
    except ConnectionClosed:
        pass
    return _Ended.BROWSER


async def _copy_to_browser(upstream: ClientConnection, browser: ServerConnection) -> None:
    try:
        async for message in upstream:
            await browser.send(message)
    except ConnectionClosed:
        pass


def _read_close(upstream: ClientConnection) -> tuple[int, str] | None:
    received = upstream.protocol.close_rcvd
    return None if received is None else (received.code, received.reason)
