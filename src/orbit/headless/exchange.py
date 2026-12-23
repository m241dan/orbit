import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Protocol

from orbit.execution.cancelling import stop_all
from orbit.headless.exchange_progress import Failed, Item, pick_item
from orbit.protocol import (
    PROTOCOL_VERSION,
    CommandEnvelope,
    Event,
    EventEnvelope,
    Hello,
    Link,
    NotConnected,
    ProtocolError,
)


class Connection(Protocol):
    """The port a headless job talks to a control plane through: it takes commands, each in its
    envelope, and streams events; ``send`` raises :class:`NotConnected` while the link is down."""

    async def send(self, envelope: CommandEnvelope, /) -> None: ...

    def events(self) -> AsyncIterator[EventEnvelope]: ...


async def exchange[T](
    connection: Connection,
    link: Link | None,
    client: str,
    hello_id: str,
    ask: Callable[[asyncio.Queue[Item]], Awaitable[T | Failed]],
) -> T | Failed:
    """The answer ``ask`` makes of the events and link changes after greeting with ``hello_id``;
    a command that can't be sent, as the link is down, fails it."""
    items: asyncio.Queue[Item] = asyncio.Queue()
    if link is not None:
        link.watch(items.put_nowait)
    pump = asyncio.create_task(pump_events(connection, items.put_nowait))
    hello = Hello(client=client, protocol_version=PROTOCOL_VERSION)
    try:
        await connection.send(CommandEnvelope(command_id=hello_id, payload=hello))
        return await ask(items)
    except NotConnected as exc:
        return Failed(str(exc))
    finally:
        await stop_all((pump,))


async def wait_for[T](
    items: asyncio.Queue[Item], pick: Callable[[Event], T | Failed | None]
) -> T | Failed:
    while True:
        picked = pick_item(await items.get(), pick)
        if picked is not None:
            return picked


async def pump_events(connection: Connection, put: Callable[[EventEnvelope | None], None]) -> None:
    """Put each event ``connection`` brings with ``put``, then ``None`` once they end, however
    they do."""
    try:
        async for envelope in connection.events():
            put(envelope)
    except ProtocolError:
        pass
    finally:
        put(None)
