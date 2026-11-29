"""Starting a batch on a control plane, and reading the batches it keeps, as ``orbit batch start``
and ``orbit batch status`` do: greeting it, then sending ``StartBatch`` or reading the
``Catalog``."""

import asyncio
from collections.abc import Awaitable, Callable

from orbit.execution.cancelling import stop_all
from orbit.headless.batch_progress import (
    HELLO_ID,
    START_ID,
    Failed,
    Item,
    Started,
    pick_answer,
    pick_catalog,
    pick_item,
)
from orbit.headless.overview_run import Connection, pump_events
from orbit.protocol import (
    PROTOCOL_VERSION,
    CommandEnvelope,
    Event,
    Hello,
    Link,
    NotConnected,
    StartBatch,
)
from orbit.protocol.batches import BatchSpec, BatchSummary


async def start_batch(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec
) -> Started | Failed:
    """Whether the control plane ``connection`` reaches, told how its ``link`` stands, if it has
    one, accepted the batch ``spec``, greeting it as ``client``, or why not."""

    async def ask(items: asyncio.Queue[Item]) -> Started | Failed:
        greeted = await _wait_for(items, pick_catalog)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
        return await _wait_for(items, pick_answer)

    return await _exchange(connection, link, client, ask)


async def read_batches(
    connection: Connection, link: Link | None, client: str
) -> tuple[BatchSummary, ...] | Failed:
    """The batches the control plane ``connection`` reaches keeps, told how its ``link``
    stands, if it has one, greeting it as ``client``, or why they can't be read."""

    async def ask(items: asyncio.Queue[Item]) -> tuple[BatchSummary, ...] | Failed:
        catalog = await _wait_for(items, pick_catalog)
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
    pump = asyncio.create_task(pump_events(connection, items.put_nowait))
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
        picked = pick_item(await items.get(), pick)
        if picked is not None:
            return picked
