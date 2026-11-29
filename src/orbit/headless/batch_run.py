"""Starting a batch on a control plane, and reading the batches it keeps, as ``orbit batch start``
and ``orbit batch status`` do: greeting it, then sending ``StartBatch`` or reading the
``Catalog``."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from orbit.execution.cancelling import stop_all
from orbit.headless.overview_progress import word_link_failure
from orbit.headless.overview_run import Connection
from orbit.protocol import (
    PROTOCOL_VERSION,
    Catalog,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Event,
    EventEnvelope,
    Hello,
    Link,
    LinkState,
    NotConnected,
    ProtocolError,
    StartBatch,
)
from orbit.protocol.batches import BatchSpec, BatchSummary
from orbit.wording import strip_controls

HELLO_ID = "batch-hello"
START_ID = "batch-start"
"""The ids ``orbit batch`` sends its ``Hello`` and its ``StartBatch`` with."""

CLOSED = "The connection to orbit closed."
"""Why a command failed when the control plane's events ended before it was answered."""

type Item = EventEnvelope | LinkState | None
"""What a command waits on: an event, its link moving, or the end of the events."""


@dataclass(frozen=True)
class Started:
    """The control plane accepted the batch."""


@dataclass(frozen=True)
class Failed:
    """The control plane couldn't be asked, or refused, as ``message`` says."""

    message: str


async def start_batch(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec
) -> Started | Failed:
    """Whether the control plane ``connection`` reaches, told how its ``link`` stands, if it has
    one, accepted the batch ``spec``, greeting it as ``client``, or why not."""

    async def ask(items: asyncio.Queue[Item]) -> Started | Failed:
        greeted = await _wait_for(items, _pick_catalog)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
        return await _wait_for(items, _pick_answer)

    return await _exchange(connection, link, client, ask)


async def read_batches(
    connection: Connection, link: Link | None, client: str
) -> tuple[BatchSummary, ...] | Failed:
    """The batches the control plane ``connection`` reaches keeps, told how its ``link``
    stands, if it has one, greeting it as ``client``, or why they can't be read."""

    async def ask(items: asyncio.Queue[Item]) -> tuple[BatchSummary, ...] | Failed:
        catalog = await _wait_for(items, _pick_catalog)
        return catalog if isinstance(catalog, Failed) else catalog.batches

    return await _exchange(connection, link, client, ask)


async def _exchange[T](
    connection: Connection,
    link: Link | None,
    client: str,
    ask: Callable[[asyncio.Queue[Item]], Awaitable[T | Failed]],
) -> T | Failed:
    """What ``ask`` makes of what the control plane ``connection`` reaches tells, once greeted
    as ``client``, with its ``link``'s moves, if it has one; a command that can't be sent, as
    the link is down, fails it."""
    items: asyncio.Queue[Item] = asyncio.Queue()
    if link is not None:
        link.watch(items.put_nowait)
    pump = asyncio.create_task(_pump_events(connection, items))
    hello = Hello(client=client, protocol_version=PROTOCOL_VERSION)
    try:
        await connection.send(CommandEnvelope(command_id=HELLO_ID, payload=hello))
        return await ask(items)
    except NotConnected as exc:
        return Failed(str(exc))
    finally:
        await stop_all((pump,))


async def _wait_for[T](
    items: asyncio.Queue[Item], pick: Callable[[Event], T | Failed | None]
) -> T | Failed:
    """The first of what ``pick`` makes of the events in ``items`` that isn't none, or why the
    link or the events ended first."""
    while True:
        item = await items.get()
        if item is None:
            return Failed(CLOSED)
        picked = pick(item.payload) if isinstance(item, EventEnvelope) else _fail_link(item)
        if picked is not None:
            return picked


def _fail_link(link: LinkState) -> Failed | None:
    """Why the link, now ``link``, failed for good; none while it's up or being retried."""
    failure = word_link_failure(link)
    return None if failure is None else Failed(failure)


def _pick_catalog(event: Event) -> Catalog | Failed | None:
    """The catalog ``event`` is, or why ``event`` refused the greeting."""
    if isinstance(event, Catalog):
        return event
    return _pick_refusal(event, HELLO_ID)


def _pick_answer(event: Event) -> Started | Failed | None:
    """Whether ``event`` accepted the batch, or why it refused it."""
    if isinstance(event, CommandAccepted) and event.command_id == START_ID:
        return Started()
    return _pick_refusal(event, START_ID)


def _pick_refusal(event: Event, command_id: str) -> Failed | None:
    """Why ``event`` refused the command sent as ``command_id``, if it did."""
    if isinstance(event, CommandRefused) and event.command_id == command_id:
        return Failed(strip_controls(event.message))
    return None


async def _pump_events(connection: Connection, items: asyncio.Queue[Item]) -> None:
    """Put each event ``connection`` brings in ``items``, then ``None`` once they end, however
    they do."""
    # An event that can't be read ends the link too, which reports it, saying why.
    try:
        async for envelope in connection.events():
            items.put_nowait(envelope)
    except ProtocolError:
        pass
    finally:
        items.put_nowait(None)
