import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Protocol, overload

from orbit.execution.cancelling import stop_all
from orbit.headless.exchange_progress import (
    CLOSED,
    Failed,
    Item,
    is_item,
    pick_catalog,
    pick_item,
)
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


@dataclass(frozen=True)
class Greeting:
    client: str
    hello_id: str
    closed: str = CLOSED


class Connection(Protocol):
    """The port a headless job talks to a control plane through: it takes commands, each in its
    envelope, and streams events; ``send`` raises :class:`NotConnected` while the link is down."""

    async def send(self, envelope: CommandEnvelope, /) -> None: ...

    def events(self) -> AsyncIterator[EventEnvelope]: ...


@dataclass(frozen=True)
class Channel:
    """The way a headless job reaches a control plane: commands go through ``connection``,
    ``link`` changes are watched when there is one, and the job opens with ``greeting``."""

    connection: Connection
    link: Link | None
    greeting: Greeting


def say_lines(say: Say, lines: Iterable[str]) -> None:
    for line in lines:
        say(line)


@overload
async def exchange[T](
    channel: Channel,
    ask: Callable[[Catalog, asyncio.Queue[Item]], Awaitable[T | Failed]],
) -> T | Failed: ...


@overload
async def exchange[T, E](
    channel: Channel,
    ask: Callable[[Catalog, asyncio.Queue[Item | E]], Awaitable[T | Failed]],
    sources: Sequence[Source[E]],
) -> T | E | Failed: ...


async def exchange[T, E](
    channel: Channel,
    ask: Callable[[Catalog, asyncio.Queue[Item | E]], Awaitable[T | Failed]],
    sources: Sequence[Source[E]] = (),
) -> T | E | Failed:
    """The answer ``ask`` makes of the catalog and the events, link changes and items ``sources``
    put after it, once ``channel`` greets; the hello refused, the link failing or closing before the
    catalog, or a command that can't be sent, as the link is down, fails it without asking, the
    events ending failing it with the greeting's ``closed``, and an item a source puts before the
    catalog ends it as that item."""
    greeting = channel.greeting

    async def answer(items: asyncio.Queue[Item | E]) -> T | E | Failed:
        catalog = await wait_for(
            items, partial(pick_catalog, hello_id=greeting.hello_id), greeting.closed
        )
        return await ask(catalog, items) if isinstance(catalog, Catalog) else catalog

    return await converse(channel, answer, sources)


async def converse[T, E](
    channel: Channel,
    answer: Callable[[asyncio.Queue[Item | E]], Awaitable[T | Failed]],
    sources: Sequence[Source[E]] = (),
) -> T | Failed:
    """The answer ``answer`` makes of every event, link change and item ``sources`` put once
    ``channel`` greets, the greeting's own answers included; a command that can't be sent, as the
    link is down, fails it."""
    greeting = channel.greeting

    async def greet_then_answer(items: asyncio.Queue[Item | E]) -> T | Failed:
        hello = Hello(client=greeting.client, protocol_version=PROTOCOL_VERSION)
        await send_command(channel.connection, greeting.hello_id, hello)
        return await answer(items)

    return await listen(channel.connection, channel.link, greet_then_answer, sources)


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


@overload
async def wait_for[T](
    items: asyncio.Queue[Item], pick: Callable[[Event], T | Failed | None], closed: str = ...
) -> T | Failed: ...


@overload
async def wait_for[T, E](
    items: asyncio.Queue[Item | E], pick: Callable[[Event], T | Failed | None], closed: str = ...
) -> T | E | Failed: ...


async def wait_for[T, E](
    items: asyncio.Queue[Item | E],
    pick: Callable[[Event], T | Failed | None],
    closed: str = CLOSED,
) -> T | E | Failed:
    """What ``pick`` first makes of an event, a failing link, or the events ending, which fails
    with ``closed``; an item a source put that isn't an event or a link change ends it as that
    item."""
    while True:
        item = await items.get()
        if not is_item(item):
            return item
        picked = pick_item(item, pick, closed)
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
