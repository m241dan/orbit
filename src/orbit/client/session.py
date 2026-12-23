import asyncio
import random
import ssl
import time
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed
from websockets.frames import Close

from orbit.client import messages
from orbit.client.tls import refuse_plaintext
from orbit.client.token import TokenUnreadable, read_token
from orbit.client.upgrade import HandshakeRefused, TokenRejected, open_connection
from orbit.execution.cancelling import stop
from orbit.protocol import (
    GOING_AWAY,
    MESSAGE_TOO_BIG,
    NORMAL,
    Attach,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Connected,
    Ended,
    EventEnvelope,
    HandshakeFailed,
    Hello,
    LinkState,
    NotConnected,
    ProtocolError,
    Reconnecting,
    Snapshot,
    Stopped,
    TokenRefused,
    Watch,
    decode_event,
    encode,
)

PING_INTERVAL = timedelta(seconds=20)


_MOST_DOUBLINGS = 64

_FINAL_CLOSES = frozenset({NORMAL, MESSAGE_TOO_BIG})


@dataclass(frozen=True)
class Backoff:
    """How long to wait before each attempt to reconnect: ``first`` seconds, doubling up to
    ``most``, each cut at random by up to ``jitter`` of itself."""

    first: float = 0.5
    most: float = 10.0
    jitter: float = 0.5

    def delay(self, failures: int, chance: float) -> float:
        """The wait after ``failures`` attempts in a row failed, ``chance`` a random number from 0
        up to 1."""
        doubled = self.first * 2.0 ** min(failures, _MOST_DOUBLINGS)
        return min(self.most, doubled) * (1 - self.jitter * chance)


BACKOFF = Backoff()


class _TurnedAway(Exception):
    pass


class _Ended(Exception):
    pass


def _closing(websocket: ClientConnection) -> Close | None:
    return websocket.protocol.close_rcvd or websocket.protocol.close_sent


class WebSocketSession:
    """The control plane at ``url``, shown the token in ``token_file``, read afresh for each attempt
    to connect, or else the client certificate in ``ssl_context``; a lost connection is retried
    as ``backoff`` says, the last ``Hello``, ``Attach`` and ``Watch`` sent again. Raises
    :class:`PlaintextRefused` for a ``ws://`` URL to a host beyond loopback."""

    def __init__(
        self,
        url: str,
        token_file: Path | None,
        backoff: Backoff = BACKOFF,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        refuse_plaintext(url)
        self.url = url
        self._ssl_context = ssl_context
        self._token_file = token_file
        self._backoff = backoff
        self._events: asyncio.Queue[EventEnvelope | Exception | None] = asyncio.Queue()
        self._open_websocket: ClientConnection | None = None
        self._greeted_websocket: ClientConnection | None = None
        self._last_hello: CommandEnvelope | None = None
        self._last_attach: CommandEnvelope | None = None
        self._last_watch: CommandEnvelope | None = None
        self._attach_pending = False
        self._attach_accepted = False
        self._last_viewed: Attach | None = None
        self._last_seq: int | None = None
        self._ever_linked = False
        self._watchers: list[Callable[[LinkState], None]] = []
        self.state: LinkState | None = None
        self._running: asyncio.Task[None] | None = None
        self._closed = False

    def watch(self, changed: Callable[[LinkState], None]) -> None:
        self._watchers.append(changed)

    async def send(self, envelope: CommandEnvelope) -> None:
        """Send ``envelope``. Raises :class:`NotConnected` while the connection is down, unless it
        holds a ``Hello`` or a ``Watch``, which is sent on connecting."""
        self._start()
        if isinstance(envelope.payload, Hello):
            self._last_hello = envelope
            with suppress(NotConnected):
                await self._send_now(self._greeting(envelope))
            return
        if isinstance(envelope.payload, Watch):
            self._last_watch = envelope
            with suppress(NotConnected):
                await self._send_now(envelope)
            return
        if isinstance(envelope.payload, Attach):
            await self._send_attach(envelope)
            return
        await self._send_now(envelope)

    def events(self) -> AsyncIterator[EventEnvelope]:
        """The events the control plane sends, across reconnections, until the session closes.
        Raises :class:`ProtocolError` for one that can't be read, and any error keeping connected
        didn't expect, such as a watcher's."""
        self._start()
        return self._received()

    async def close(self) -> None:
        self._closed = True
        if self._open_websocket is not None:
            await self._open_websocket.close()
        try:
            if self._running is not None:
                await stop(self._running)
        finally:
            self._events.put_nowait(None)

    def _start(self) -> None:
        if self._running is None and not self._closed:
            self._running = asyncio.create_task(self._run())

    async def _received(self) -> AsyncIterator[EventEnvelope]:
        while (item := await self._events.get()) is not None:
            if isinstance(item, Exception):
                raise item
            yield item

    async def _send_now(self, envelope: CommandEnvelope) -> None:
        websocket = self._greeted_websocket
        if websocket is None:
            raise NotConnected()
        try:
            await websocket.send(encode(envelope))
        except ConnectionClosed:
            raise NotConnected() from None

    async def _send_attach(self, attach: CommandEnvelope) -> None:
        previous = self._last_attach, self._attach_pending, self._attach_accepted
        self._last_attach, self._attach_pending, self._attach_accepted = attach, True, False
        try:
            await self._send_now(attach)
        except NotConnected:
            self._last_attach, self._attach_pending, self._attach_accepted = previous
            raise

    def _greeting(self, hello: CommandEnvelope) -> CommandEnvelope:
        if self._last_seq is None:
            return hello
        payload = hello.payload.model_copy(update={"since": self._last_seq})
        return hello.model_copy(update={"payload": payload})

    async def _run(self) -> None:
        try:
            await self._link()
        except Exception as error:
            self._events.put_nowait(error)
            if not isinstance(self.state, Ended):
                with suppress(Exception):
                    self._report(Ended(self.url, str(error)))

    async def _link(self) -> None:
        try:
            await self._keep_connected()
        except _TurnedAway as error:
            self._report(TokenRefused(str(error)))
        except HandshakeRefused as error:
            self._report(HandshakeFailed(self.url, str(error)))
        except _Ended as ended:
            self._report(Ended(self.url, str(ended)))
        except ProtocolError as error:
            self._events.put_nowait(error)
            self._report(Ended(self.url, f"An event can't be read: {error}"))

    async def _keep_connected(self) -> None:
        failures = 0
        while True:
            websocket = await self._connect()
            if websocket is not None and await self._linked(websocket):
                failures = 0
            if self._closed:
                return
            self._lost()
            await asyncio.sleep(self._backoff.delay(failures, random.random()))
            failures += 1

    async def _connect(self) -> ClientConnection | None:
        token = self._token()
        try:
            return await open_connection(
                self.url,
                token,
                ssl_context=self._ssl_context,
                linked=self._ever_linked,
                ping_interval=PING_INTERVAL.total_seconds(),
                ping_timeout=PING_INTERVAL.total_seconds(),
                max_size=None,
            )
        except TokenRejected:
            raise _TurnedAway(messages.TOKEN_REFUSED.format(path=self._token_file)) from None

    def _token(self) -> str | None:
        if self._token_file is None:
            return None
        try:
            return read_token(self._token_file)
        except TokenUnreadable as error:
            raise _TurnedAway(str(error)) from None

    async def _linked(self, websocket: ClientConnection) -> bool:
        async with websocket:
            self._open_websocket = websocket
            self._ever_linked = True
            try:
                received = await self._greeted(websocket) and await self._use(websocket)
            finally:
                self._open_websocket = self._greeted_websocket = None
        self._closed_as(_closing(websocket))
        return received

    async def _greeted(self, websocket: ClientConnection) -> bool:
        try:
            await self._greet(websocket)
        except ConnectionClosed:
            return False
        return True

    async def _use(self, websocket: ClientConnection) -> bool:
        self._greeted_websocket = websocket
        self._report(Connected(self.url))
        return await self._read(websocket)

    def _closed_as(self, close: Close | None) -> None:
        if close is None:
            return
        if close.code == GOING_AWAY:
            self._report(Stopped(self.url))
        elif close.code in _FINAL_CLOSES and not self._closed:
            raise _Ended(close.reason)

    async def _greet(self, websocket: ClientConnection) -> None:
        if self._last_hello is None:
            return
        await websocket.send(encode(self._greeting(self._last_hello)))
        if self._last_attach is not None:
            await websocket.send(encode(self._reattach(self._last_attach)))
        if self._last_watch is not None and self._watching(self._last_watch):
            await websocket.send(encode(self._last_watch))

    @staticmethod
    def _watching(watch: CommandEnvelope) -> bool:
        assert isinstance(watch.payload, Watch)
        return bool(watch.payload.streams)

    def _reattach(self, attach: CommandEnvelope) -> CommandEnvelope:
        if self._attach_pending or self._last_viewed is None:
            return attach
        return attach.model_copy(update={"payload": self._last_viewed})

    async def _read(self, websocket: ClientConnection) -> bool:
        received = False
        with suppress(ConnectionClosed):
            while True:
                envelope = decode_event(await websocket.recv(decode=True))
                received = True
                if envelope is not None:
                    self._last_seq = envelope.seq
                    self._note(envelope)
                    self._events.put_nowait(envelope)
        return received

    def _note(self, envelope: EventEnvelope) -> None:
        answer = envelope.payload
        if self._last_attach is None or not isinstance(answer, CommandAccepted | CommandRefused):
            self._note_shown(envelope)
        elif answer.command_id == self._last_attach.command_id:
            self._attach_accepted = isinstance(answer, CommandAccepted)
            self._attach_pending = self._attach_pending and self._attach_accepted

    def _note_shown(self, envelope: EventEnvelope) -> None:
        snapshot = envelope.payload
        if not isinstance(snapshot, Snapshot) or self._last_attach is None:
            return
        attached = self._last_attach.payload
        assert isinstance(attached, Attach)
        workspace = envelope.workspace or attached.workspace
        self._last_viewed = Attach(workspace=workspace, session=snapshot.session.id)
        self._attach_pending = self._attach_pending and not (
            self._attach_accepted or self._last_viewed == attached
        )

    def _lost(self) -> None:
        if not isinstance(self.state, Reconnecting):
            self._report(Reconnecting(self.url, time.monotonic()))

    def _report(self, state: LinkState) -> None:
        self.state = state
        for changed in self._watchers:
            changed(state)
