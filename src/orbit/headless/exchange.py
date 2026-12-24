import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Sequence
from functools import partial
from typing import Protocol

from orbit.execution.cancelling import stop_all
from orbit.headless.exchange_progress import Failed, Item, pick_catalog, pick_item
from orbit.protocol import (
    PROTOCOL_VERSION,
    Catalog,
    Command,
    CommandEnvelope,
    Event,
    EventEnvelope,
    Hello,
    Link,
    NotConnected,
    ProtocolError,
)

type Say = Callable[[str], None]

type Source[E] = Callable[[Callable[[E], None]], Coroutine[object, object, None]]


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
    ask: Callable[[Catalog, asyncio.Queue[Item]], Awaitable[T | Failed]],
) -> T | Failed:
    """The answer ``ask`` makes of the catalog and the events and link changes after it, once
    greeted with ``hello_id``; the hello refused, the link failing or closing before the catalog,
    or a command that can't be sent, as the link is down, fails it without asking."""

    async def answer(items: asyncio.Queue[Item]) -> T | Failed:
        catalog = await wait_for(items, partial(pick_catalog, hello_id=hello_id))
        return catalog if isinstance(catalog, Failed) else await ask(catalog, items)

    return await converse(connection, link, client, hello_id, answer)


async def converse[T](
    connection: Connection,
    link: Link | None,
    client: str,
    hello_id: str,
    answer: Callable[[asyncio.Queue[Item]], Awaitable[T | Failed]],
) -> T | Failed:
    """The answer ``answer`` makes of every event and link change once greeted with
    ``hello_id``, the greeting's own answers included; a command that can't be sent, as the
    link is down, fails it."""

    async def greet_then_answer(items: asyncio.Queue[Item]) -> T | Failed:
        hello = Hello(client=client, protocol_version=PROTOCOL_VERSION)
        await send_command(connection, hello_id, hello)
        return await answer(items)

    return await listen(connection, link, greet_then_answer)


async def listen[T, E](
    connection: Connection,
    link: Link | None,
    answer: Callable[[asyncio.Queue[Item | E]], Awaitable[T | Failed]],
    sources: Sequence[Source[E]] = (),
) -> T | Failed:
    """The answer ``answer`` makes of every event, link change and item ``sources`` put, each
    source run beside it and stopped once it ends, however it does; a command that can't be
    sent, as the link is down, fails it."""
    items: asyncio.Queue[Item | E] = asyncio.Queue()
    if link is not None:
        link.watch(items.put_nowait)
    helpers = (
        asyncio.create_task(pump_events(connection, items.put_nowait)),
        *(asyncio.create_task(source(items.put_nowait)) for source in sources),
    )
    try:
        return await answer(items)
    except NotConnected as exc:
        return Failed(str(exc))
    finally:
        await stop_all(helpers)


async def send_command(connection: Connection, command_id: str, command: Command) -> None:
    await connection.send(CommandEnvelope(command_id=command_id, payload=command))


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
