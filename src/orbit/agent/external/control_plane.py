import asyncio
import hmac
import os
import socket
import ssl
from collections.abc import Awaitable, Callable, Collection
from contextlib import suppress
from datetime import timedelta
from functools import partial
from typing import Protocol

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketDisconnected

from orbit.agent.application.closing import close_all
from orbit.agent.application.connection import ConnectionDropped, SessionConnection
from orbit.agent.application.connection_trace import closed, connection_span
from orbit.agent.domain.health import Readiness, readiness, ready_answer
from orbit.agent.domain.server import ServerSettings, client_fingerprint, is_revoked
from orbit.agent.external import tls_messages
from orbit.agent.external.client_certs import (
    CertifiedHttpProtocol,
    CertifiedWebSocketProtocol,
    certificate_subject,
    client_certificate,
    reporting_handshakes,
)
from orbit.agent.external.embedded_server import EmbeddedServer
from orbit.protocol import (
    CERTIFICATE_CHALLENGE,
    FORBIDDEN,
    GOING_AWAY,
    INVALID,
    MESSAGE_TOO_BIG,
    NORMAL,
    POLICY_VIOLATION,
    SHUTTING_DOWN,
    UNAUTHORIZED,
    UNAVAILABLE,
    UNKNOWN,
    CommandEnvelope,
    Hello,
    ProtocolError,
    bearer_token,
    decode_command,
    encode,
)
from orbit.protocol.transport import netloc
from orbit.tracing import Span, Telemetry
from orbit.wording import keep_head_bytes, word_os_error, word_unlistenable

UNAUTHORIZED_BODY = "Send the token in orbit's token file as Authorization: Bearer <token>."

BINARY_FRAME = "Send each envelope as JSON in a text frame."

HEALTH_JSON = "application/health+json"

HEALTH_PATHS = frozenset({"/healthz", "/readyz"})

SHUTDOWN_GRACE = timedelta(seconds=5)

_CLOSE_REASON_MAX_BYTES = 123
_RFC6455_NO_STATUS_RECEIVED = 1005
_RFC6455_CLOSED_WITHOUT_FRAME = 1006

Say = Callable[[str], None]


class Connectable(Protocol):
    def connect(self) -> SessionConnection: ...

    @property
    def read_only(self) -> bool: ...

    @property
    def storage_halted(self) -> bool: ...

    @property
    def telemetry(self) -> Telemetry: ...


class ListenFailed(Exception):
    def __init__(self, host: str, port: int, error: OSError) -> None:
        super().__init__(word_unlistenable(f"{host}:{port}", error))
        self.port = port
        self.error = error
        self.reason = word_os_error(error)


def _strip_bind_address(error: OSError) -> OSError:
    return OSError(error.errno, os.strerror(error.errno)) if error.errno else error


class _TooBig(Exception):
    pass


def close_reason(text: str) -> str:
    return keep_head_bytes(text, _CLOSE_REASON_MAX_BYTES, "")


def ws_url(host: str, port: int, secure: bool = False) -> str:
    return f"{'wss' if secure else 'ws'}://{netloc(host, port)}/"


def _decode_frame(message: Message) -> CommandEnvelope:
    text = message.get("text")
    if text is None:
        raise ProtocolError(BINARY_FRAME)
    return decode_command(text)


class _CertificateGate:
    def __init__(self, app: ASGIApp, refusal: Callable[[], Response]) -> None:
        self._app = app
        self._refusal = refusal

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if _let_through(scope):
            await self._app(scope, receive, send)
        elif scope["type"] == "websocket":
            await WebSocket(scope, receive, send).send_denial_response(self._refusal())
        else:
            await self._refusal()(scope, receive, send)


def _let_through(scope: Scope) -> bool:
    if scope["type"] == "lifespan" or scope["path"] in HEALTH_PATHS:
        return True
    return client_certificate(scope) is not None


class _Conversation:
    def __init__(
        self,
        websocket: WebSocket,
        connection: SessionConnection,
        limit: int,
        farewell: Callable[[], tuple[int, str]],
    ) -> None:
        self._websocket = websocket
        self._connection = connection
        self._limit = limit
        self._farewell = farewell
        self._closed = False
        self.client: str | None = None
        self.greeted: Callable[[str], None] = lambda client: None

    async def run(self) -> None:
        """Pass the frontend's commands to the session and the session's events back until either
        side closes, then close the connection."""
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self._read())
                group.create_task(self._write())
        finally:
            await self._connection.close()

    async def close(self, code: int, reason: str) -> None:
        """Close the WebSocket with ``code`` and ``reason``, and the connection; does nothing once
        they're closed."""
        if self._closed:
            return
        self._closed = True
        reason = close_reason(reason)
        closed(self._connection.trace, code, reason)
        await self._connection.close()
        with suppress(WebSocketDisconnect, WebSocketDisconnected):
            await self._websocket.close(code, reason)

    async def _note_gone(self, code: int, reason: str) -> None:
        if not self._closed:
            closed(self._connection.trace, code, reason)
        self._closed = True
        await self._connection.close()

    async def _read(self) -> None:
        while await self._handle_message(await self._websocket.receive()):
            pass

    async def _handle_message(self, message: Message) -> bool:
        if message["type"] == "websocket.disconnect":
            await self._note_gone(
                message.get("code", _RFC6455_NO_STATUS_RECEIVED), message.get("reason") or ""
            )
            return False
        try:
            envelope = _decode_frame(message)
        except ProtocolError as error:
            return await self._refuse_unreadable(error)
        self._note_hello(envelope)
        await self._connection.send(envelope)
        return True

    async def _refuse_unreadable(self, error: ProtocolError) -> bool:
        if error.command_id is None:
            await self.close(POLICY_VIOLATION, error.message)
            return False
        code = UNKNOWN if error.unknown else INVALID
        await self._connection.refuse(error.command_id, code, error.message)
        return True

    def _note_hello(self, envelope: CommandEnvelope) -> None:
        if isinstance(envelope.payload, Hello) and self.client is None:
            self.client = envelope.payload.client
            self.greeted(self.client)

    async def _write(self) -> None:
        try:
            async for envelope in self._connection.events():
                await self._send(encode(envelope))
        except (ConnectionDropped, _TooBig) as error:
            code = POLICY_VIOLATION if isinstance(error, ConnectionDropped) else MESSAGE_TOO_BIG
            await self.close(code, str(error))
            return
        except WebSocketDisconnect, WebSocketDisconnected:
            await self._note_gone(_RFC6455_CLOSED_WITHOUT_FRAME, "")
            return
        await self.close(*self._farewell())

    async def _send(self, text: str) -> None:
        size = len(text.encode())
        if size > self._limit:
            raise _TooBig(f"An event of {size} bytes is over the {self._limit}-byte limit")
        await self._websocket.send_text(text)


class ControlPlaneServer:
    """Serves ``plane`` on ``settings``' host and port to each frontend that shows the token
    ``token`` returns as it connects, or under mutual TLS a client certificate not among those
    :attr:`revoked` returns then, telling the user with ``say``; an empty token admits no one."""

    def __init__(
        self, plane: Connectable, token: Callable[[], str], settings: ServerSettings, say: Say
    ) -> None:
        self._plane = plane
        self._token = token
        self._settings = settings
        self._say = say
        self._open: set[_Conversation] = set()
        self._stopping = False
        self._accepting = False
        self._server: uvicorn.Server | None = None
        self._serving: asyncio.Task[None] | None = None
        self.revoked: Callable[[], Collection[str]] = lambda: settings.revoked

    async def start(self) -> str:
        """Listen for frontends; returns the server's URL, with the port it listens on.

        Raises :class:`ListenFailed` if it can't listen there.
        """
        host, port = self._settings.host, self._settings.port
        try:
            family = socket.AF_INET6 if ":" in host else socket.AF_INET
            sock = socket.create_server((host, port), family=family)
        except OSError as exc:
            raise ListenFailed(host, port, _strip_bind_address(exc)) from None
        try:
            url = ws_url(host, sock.getsockname()[1], self._settings.secure)
            server = EmbeddedServer(self._config())
        except BaseException:
            sock.close()
            raise
        self._serving = await server.start_serving(sock, "Orbit's control plane failed to start.")
        self._server = server
        self._accepting = True
        return url

    def readiness(self) -> Readiness:
        return readiness(
            accepting=self._accepting,
            stopping=self._stopping,
            halted=self._plane.storage_halted,
            read_only=self._plane.read_only,
        )

    def app(self) -> Starlette:
        routes = [
            WebSocketRoute("/", self._websocket),
            Route("/healthz", _healthz, methods=["GET"]),
            Route("/readyz", self._readyz, methods=["GET"]),
        ]
        gate = [Middleware(_CertificateGate, refusal=self._no_certificate)]
        return Starlette(routes=routes, middleware=gate if self._settings.mutual else [])

    def _config(self) -> uvicorn.Config:
        return uvicorn.Config(
            self.app(),
            ssl_certfile=self._settings.cert if self._settings.secure else None,
            ssl_keyfile=self._settings.key if self._settings.secure else None,
            ssl_ca_certs=self._settings.client_ca if self._settings.mutual else None,
            ssl_cert_reqs=ssl.CERT_OPTIONAL if self._settings.mutual else ssl.CERT_NONE,
            ssl_context_factory=self._ssl_context if self._settings.mutual else None,
            log_config=None,
            lifespan="off",
            http=self._http_protocol(),
            ws=CertifiedWebSocketProtocol,
            ws_max_size=self._settings.max_message_bytes,
            timeout_graceful_shutdown=int(SHUTDOWN_GRACE.total_seconds()),
        )

    def _http_protocol(self) -> type[asyncio.Protocol] | str:
        return CertifiedHttpProtocol if self._settings.mutual else "auto"

    def _ssl_context(
        self, config: uvicorn.Config, default: Callable[[], ssl.SSLContext]
    ) -> ssl.SSLContext:
        context = default()
        assert self._settings.client_ca is not None
        context.sslobject_class = reporting_handshakes(self._say, self._settings.client_ca)
        return context

    async def stop(self, close_session: Callable[[], Awaitable[None]]) -> None:
        """Stop accepting frontends, ``close_session``, then close every WebSocket and stop serving;
        each step runs even if one before it fails or the stop is cancelled."""
        server, serving = self._server, self._serving
        if server is None or serving is None:
            return
        self._stopping = True
        for listener in server.servers:
            listener.close()
        await close_all([close_session, self._close_open, partial(_stop_serving, server, serving)])

    async def _close_open(self) -> None:
        await close_all(
            [
                partial(conversation.close, GOING_AWAY, SHUTTING_DOWN)
                for conversation in tuple(self._open)
            ]
        )

    async def _readyz(self, request: Request) -> JSONResponse:
        status, body = ready_answer(self.readiness())
        return JSONResponse(body, status, media_type=HEALTH_JSON)

    def _farewell(self) -> tuple[int, str]:
        return (GOING_AWAY, SHUTTING_DOWN) if self._stopping else (NORMAL, "")

    def _authorized(self, websocket: WebSocket) -> bool:
        token = self._token().encode()
        return bool(token) and hmac.compare_digest(bearer_token(websocket.headers).encode(), token)

    def _refusal(self, websocket: WebSocket) -> PlainTextResponse | None:
        if self._settings.uses_token:
            unauthorized = PlainTextResponse(UNAUTHORIZED_BODY, UNAUTHORIZED)
            refusal = None if self._authorized(websocket) else unauthorized
        else:
            refusal = self._uncertified(client_certificate(websocket.scope))
        if refusal is None and self._stopping:
            return PlainTextResponse(SHUTTING_DOWN, UNAVAILABLE)
        return refusal

    def _no_certificate(self) -> PlainTextResponse:
        message = tls_messages.CLIENT_CERT_REQUIRED.format(client_ca=self._settings.client_ca)
        self._say(message)
        headers = {"WWW-Authenticate": CERTIFICATE_CHALLENGE}
        return PlainTextResponse(message, UNAUTHORIZED, headers=headers)

    def _uncertified(self, der: bytes | None) -> PlainTextResponse | None:
        if der is None:
            return self._no_certificate()
        fingerprint = client_fingerprint(der)
        if is_revoked(fingerprint, self.revoked()):
            refusal = tls_messages.REVOKED.format(fingerprint=fingerprint)
            return PlainTextResponse(refusal, FORBIDDEN)
        return None

    async def _websocket(self, websocket: WebSocket) -> None:
        refusal = self._refusal(websocket)
        if refusal is not None:
            await websocket.send_denial_response(refusal)
            return
        await websocket.accept()
        span = connection_span(self._plane.telemetry, websocket.client)
        try:
            await self._serve(websocket, span)
        finally:
            span.end()

    async def _serve(self, websocket: WebSocket, span: Span) -> None:
        if self._stopping:
            closed(span, GOING_AWAY, close_reason(SHUTTING_DOWN))
            await websocket.close(GOING_AWAY, close_reason(SHUTTING_DOWN))
            return
        peer = _peer(websocket)
        connection = self._plane.connect()
        connection.trace = span
        conversation = _Conversation(
            websocket, connection, self._settings.max_message_bytes, self._farewell
        )
        conversation.greeted = lambda name: self._say(f"{name} connected from {peer}.")
        self._open.add(conversation)
        try:
            await conversation.run()
        finally:
            self._open.discard(conversation)
            if conversation.client is not None:
                self._say(f"{conversation.client} disconnected from {peer}.")


async def _stop_serving(server: uvicorn.Server, serving: asyncio.Task[None]) -> None:
    server.should_exit = True
    await serving


async def _healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "pass"}, media_type=HEALTH_JSON)


def _peer(websocket: WebSocket) -> str:
    client = websocket.client
    peer = f"{client.host}:{client.port}" if client else "an unknown address"
    der = client_certificate(websocket.scope)
    if der is None:
        return peer
    return f"{peer} as {certificate_subject(der)} ({client_fingerprint(der)})"
