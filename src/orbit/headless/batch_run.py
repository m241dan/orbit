import asyncio
from collections.abc import Awaitable, Callable
from functools import partial

from orbit.execution.cancelling import stop_all
from orbit.headless.batch_progress import (
    HELLO_ID,
    START_ID,
    Failed,
    Finished,
    Item,
    Started,
    pick_answer,
    pick_catalog,
    pick_change,
    pick_item,
    pick_start,
    pick_start_answer,
    word_accepted,
)
from orbit.headless.batch_status import (
    word_batch_detail,
    word_changes,
    word_finished,
    word_unknown_batch,
)
from orbit.headless.overview_run import Connection, pump_events
from orbit.protocol import (
    PROTOCOL_VERSION,
    Command,
    CommandEnvelope,
    DeleteBatch,
    Event,
    Hello,
    Link,
    NotConnected,
    ResumeBatch,
    StartBatch,
    StopBatch,
)
from orbit.protocol.batches import BatchSpec, BatchSummary, BatchUpdate, find_batch


async def start_batch(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec
) -> Started | BatchUpdate | Failed:
    async def ask(items: asyncio.Queue[Item]) -> Started | BatchUpdate | Failed:
        greeted = await _wait_for(items, pick_catalog)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
        return await _wait_for(items, pick_start_answer)

    return await _exchange(connection, link, client, ask)


async def change_batch(
    connection: Connection,
    link: Link | None,
    client: str,
    command: StopBatch | ResumeBatch | DeleteBatch,
) -> Started | Failed:
    return await _send(connection, link, client, command)


async def _send(
    connection: Connection, link: Link | None, client: str, command: Command
) -> Started | Failed:
    async def ask(items: asyncio.Queue[Item]) -> Started | Failed:
        greeted = await _wait_for(items, pick_catalog)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=command))
        return await _wait_for(items, pick_answer)

    return await _exchange(connection, link, client, ask)


async def read_batches(
    connection: Connection, link: Link | None, client: str
) -> tuple[BatchSummary, ...] | Failed:
    async def ask(items: asyncio.Queue[Item]) -> tuple[BatchSummary, ...] | Failed:
        catalog = await _wait_for(items, pick_catalog)
        return catalog if isinstance(catalog, Failed) else catalog.batches

    return await _exchange(connection, link, client, ask)


type Say = Callable[[str], None]


async def start_and_follow(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec, say: Say
) -> Finished | Failed:
    async def ask(items: asyncio.Queue[Item]) -> Finished | Failed:
        greeted = await _wait_for(items, pick_catalog)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
        started = await _wait_for_start(items, spec.name)
        if isinstance(started, Failed):
            return started
        outcome, last = started
        say(word_accepted(spec, outcome))
        return await follow(items, spec.name, last, say)

    return await _exchange(connection, link, client, ask)


async def _wait_for_start(
    items: asyncio.Queue[Item], name: str
) -> tuple[Started | BatchUpdate, BatchSummary | None] | Failed:
    last: BatchSummary | None = None
    while True:
        picked: Started | BatchUpdate | BatchSummary | Failed = await _wait_for(
            items, partial(pick_start, name=name)
        )
        match picked:
            case Started() | BatchUpdate():
                return picked, last
            case Failed():
                return picked
            case _:
                last = picked


async def read_and_follow(
    connection: Connection, link: Link | None, client: str, name: str, say: Say
) -> Finished | Failed:
    async def ask(items: asyncio.Queue[Item]) -> Finished | Failed:
        catalog = await _wait_for(items, pick_catalog)
        if isinstance(catalog, Failed):
            return catalog
        batch = find_batch(catalog.batches, name)
        if batch is None:
            return Failed(word_unknown_batch(name))
        for line in word_batch_detail(batch):
            say(line)
        return await follow(items, name, batch, say)

    return await _exchange(connection, link, client, ask)


async def follow(
    items: asyncio.Queue[Item], name: str, last: BatchSummary | None, say: Say
) -> Finished | Failed:
    while last is None or last.state != "finished":
        batch = await _wait_for(items, partial(pick_change, name=name))
        if isinstance(batch, Failed):
            return batch
        for line in word_changes(last, batch):
            say(line)
        last = batch
    say(word_finished(last))
    return Finished()


async def _exchange[T](
    connection: Connection,
    link: Link | None,
    client: str,
    ask: Callable[[asyncio.Queue[Item]], Awaitable[T | Failed]],
) -> T | Failed:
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
    while True:
        picked = pick_item(await items.get(), pick)
        if picked is not None:
            return picked
