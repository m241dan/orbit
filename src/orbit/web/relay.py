"""The relay's server: the built web app and its two JSON answers over HTTP, and each browser
WebSocket carried to a WebSocket of its own to the control plane."""

import asyncio
import json
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from http import HTTPStatus
from pathlib import Path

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
from orbit.execution.cancelling import stop_all
from orbit.web.closes import (
    HANDSHAKE_REFUSED_CLOSE,
    TOKEN_REFUSED_CLOSE,
    UNREACHABLE_CLOSE,
    UNREACHABLE_REASON,
)
from orbit.web.rules import (
    CONTENT_SECURITY_POLICY,
    CONTENT_TYPE_OPTIONS,
    FRAME_OPTIONS,
    cut_reason,
    find_asset,
    is_host_accepted,
    is_origin_accepted,
    pick_cache_control,
    pick_content_type,
)

_UNSENDABLE_CLOSES = frozenset({1005, 1006, 1015})
"""Close codes that name no close frame, so the relay can't pass them on."""


@dataclass(frozen=True)
class WebConfig:
    """What the relay serves: it listens on ``host`` and ``port``, serves the built app from
    ``assets``, answers ``url``, the control plane's, and ``version``, orbit's, in
    ``/config.json``, and answers a ``Host`` naming loopback or one of ``allowed_hosts``."""

    host: str
    port: int
    assets: Path
    url: str
    allowed_hosts: frozenset[str]
    version: str


UpstreamOpener = Callable[[bool], Awaitable[ClientConnection | None]]
"""Opens a WebSocket to the control plane, given whether a connection was made before; none when
it can't be reached. Raises :class:`TokenRejected`, whose message says why, or
:class:`TokenUnreadable` if the token won't do, and :class:`HandshakeRefused` if the connection
can't be made safely."""


class _Ended(Enum):
    """Which side of a relayed pair ended it."""

    BROWSER = "browser"
    UPSTREAM = "upstream"
    BINARY = "binary"


def open_upstream_for(
    url: str, token_file: Path | None, ssl_context: ssl.SSLContext | None
) -> UpstreamOpener:
    """The opener of WebSockets to the control plane at ``url``, showing the token read afresh
    from ``token_file`` on each, or without one the client certificate in ``ssl_context``, which
    also verifies the control plane."""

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
    """Serve the web app and relay its WebSockets as ``config`` says, opening each upstream with
    ``open_upstream``, and tell ``ready`` the URL served; runs until cancelled, then closes every
    relayed pair and the listener.

    Raises :class:`OSError` if it can't listen.
    """
    pairs: set[asyncio.Task[None]] = set()

    async def handle(browser: ServerConnection) -> None:
        task = asyncio.current_task()
        assert task is not None
        pairs.add(task)
        try:
            await _carry_browser(browser, open_upstream)
        finally:
            pairs.discard(task)

    async def answer(connection: ServerConnection, request: Request) -> Response | None:
        return await _answer(config, request)

    async with serve(
        handle, config.host, config.port, process_request=answer, max_size=None
    ) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        ready(_build_served_url(config.host, port))
        try:
            await asyncio.Future()
        finally:
            await stop_all(set(pairs))


def _build_served_url(host: str, port: int) -> str:
    """The URL of the relay listening on ``host`` and ``port``."""
    shown = f"[{host}]" if ":" in host else host
    return f"http://{shown}:{port}/"


async def _answer(config: WebConfig, request: Request) -> Response | None:
    """The answer to ``request``, or none to let its WebSocket upgrade through."""
    host = _read_single_header(request.headers, "Host")
    if not is_host_accepted(host, config.allowed_hosts):
        return _answer_status(HTTPStatus.FORBIDDEN)
    if _route(request.path) != "/ws":
        return await _answer_http(config, request)
    if is_origin_accepted(host, _read_single_header(request.headers, "Origin")):
        return None
    return _answer_status(HTTPStatus.FORBIDDEN)


async def _answer_http(config: WebConfig, request: Request) -> Response:
    """The answer to ``request``, a plain HTTP one."""
    route = _route(request.path)
    if route == "/healthz":
        return _answer_json({"status": "pass"})
    if route == "/config.json":
        return _answer_json({"url": config.url, "version": config.version})
    if request.method != "GET":
        return _answer_status(HTTPStatus.METHOD_NOT_ALLOWED)
    return await _serve_asset(config.assets, request.path)


def _route(request_path: str) -> str:
    """``request_path`` without its query."""
    return request_path.partition("?")[0]


def _read_single_header(headers: Headers, name: str) -> str | None:
    """The value of the header ``name`` in ``headers``; none when it's missing or repeated."""
    values = headers.get_all(name)
    return values[0] if len(values) == 1 else None


async def _serve_asset(assets: Path, request_path: str) -> Response:
    """The file under ``assets`` that ``request_path`` names, or 404."""
    relative = find_asset(request_path)
    body = None if relative is None else await asyncio.to_thread(_read_asset, assets, relative)
    if relative is None or body is None:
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
    """The contents of the file at ``relative`` under ``assets``; none when it's missing, a
    directory, unreadable, or resolves, through symlinks too, outside ``assets``."""
    root = assets.resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        return None
    try:
        return target.read_bytes()
    except OSError:
        return None


def _answer_json(value: dict[str, str]) -> Response:
    """A 200 answer carrying ``value`` as JSON."""
    body = json.dumps(value).encode()
    return _build_response(HTTPStatus.OK, body, [("Content-Type", "application/json")])


def _answer_status(status: HTTPStatus) -> Response:
    """An answer with ``status``, its phrase as plain text."""
    body = f"{status.phrase}\n".encode()
    return _build_response(status, body, [("Content-Type", "text/plain; charset=utf-8")])


def _build_response(status: HTTPStatus, body: bytes, headers: list[tuple[str, str]]) -> Response:
    """An answer with ``status``, ``body`` and ``headers``, the body's length, and the headers
    that keep other pages from framing it."""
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


async def _carry_browser(browser: ServerConnection, open_upstream: UpstreamOpener) -> None:
    """Carry ``browser``'s WebSocket to one ``open_upstream`` opens, until either closes, or
    close it saying why none could be opened; cancelled, close the browser as going away."""
    request = browser.request
    assert request is not None
    try:
        opened = await _open_upstream(_is_linked(request.path), open_upstream)
        if isinstance(opened, ClientConnection):
            await _carry_frames(browser, opened)
        else:
            await browser.close(*opened)
    except asyncio.CancelledError:
        await browser.close(CloseCode.GOING_AWAY)
        raise


def _is_linked(request_path: str) -> bool:
    """Whether ``request_path``'s query says the browser connected before."""
    return "linked=1" in request_path.partition("?")[2].split("&")


async def _open_upstream(
    linked: bool, open_upstream: UpstreamOpener
) -> ClientConnection | tuple[int, str]:
    """The upstream ``open_upstream`` opens, told whether the browser is ``linked``, or the code
    and reason to close the browser with when none can be opened."""
    try:
        upstream = await open_upstream(linked)
    except (TokenRejected, TokenUnreadable) as error:
        return TOKEN_REFUSED_CLOSE, cut_reason(str(error))
    except HandshakeRefused as error:
        return HANDSHAKE_REFUSED_CLOSE, cut_reason(str(error))
    return (UNREACHABLE_CLOSE, UNREACHABLE_REASON) if upstream is None else upstream


async def _carry_frames(browser: ServerConnection, upstream: ClientConnection) -> None:
    """Copy frames between ``browser`` and ``upstream``, both ways at once, until either closes,
    then close the other: the browser as the upstream closed, the upstream as normal, or both as
    unsupported data when the browser sent a binary frame."""
    try:
        ended = await _copy_both(browser, upstream)
        if ended is _Ended.BINARY:
            await browser.close(CloseCode.UNSUPPORTED_DATA)
            await upstream.close(CloseCode.UNSUPPORTED_DATA)
        elif ended is _Ended.UPSTREAM:
            await browser.close(*_choose_browser_close(upstream))
        else:
            await upstream.close(CloseCode.NORMAL_CLOSURE)
    finally:
        await upstream.close()


async def _copy_both(browser: ServerConnection, upstream: ClientConnection) -> _Ended:
    """Which side ended copying frames between ``browser`` and ``upstream``, each way in a task
    of its own, both stopped before this returns."""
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
    """Copy ``browser``'s text frames to ``upstream`` until either closes, or until a binary
    frame, which the protocol doesn't use."""
    try:
        async for message in browser:
            if isinstance(message, bytes):
                return _Ended.BINARY
            await upstream.send(message)
    except ConnectionClosed:
        pass
    return _Ended.BROWSER


async def _copy_to_browser(upstream: ClientConnection, browser: ServerConnection) -> None:
    """Copy ``upstream``'s frames to ``browser`` until either closes."""
    try:
        async for message in upstream:
            await browser.send(message)
    except ConnectionClosed:
        pass


def _choose_browser_close(upstream: ClientConnection) -> tuple[int, str]:
    """The code and reason to close the browser with after ``upstream`` closed: its close
    frame's, or unreachable when it sent none the relay can pass on."""
    received = upstream.protocol.close_rcvd
    if received is None or received.code in _UNSENDABLE_CLOSES:
        return UNREACHABLE_CLOSE, UNREACHABLE_REASON
    return received.code, cut_reason(received.reason)
