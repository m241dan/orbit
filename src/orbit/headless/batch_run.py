import asyncio
from collections.abc import Callable
from functools import partial

from orbit.headless.batch_progress import (
    HELLO_ID,
    START_ID,
    Finished,
    Started,
    pick_answer,
    pick_change,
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
from orbit.headless.exchange import Connection, exchange, wait_for
from orbit.headless.exchange_progress import Failed, Item, pick_catalog
from orbit.protocol import (
    Command,
    CommandEnvelope,
    DeleteBatch,
    Link,
    ResumeBatch,
    StartBatch,
    StopBatch,
)
from orbit.protocol.batches import BatchSpec, BatchSummary, BatchUpdate, find_batch

_pick_greeting = partial(pick_catalog, hello_id=HELLO_ID)


async def start_batch(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec
) -> Started | BatchUpdate | Failed:
    async def ask(items: asyncio.Queue[Item]) -> Started | BatchUpdate | Failed:
        greeted = await wait_for(items, _pick_greeting)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
        return await wait_for(items, pick_start_answer)

    return await exchange(connection, link, client, HELLO_ID, ask)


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
        greeted = await wait_for(items, _pick_greeting)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=command))
        return await wait_for(items, pick_answer)

    return await exchange(connection, link, client, HELLO_ID, ask)


async def read_batches(
    connection: Connection, link: Link | None, client: str
) -> tuple[BatchSummary, ...] | Failed:
    async def ask(items: asyncio.Queue[Item]) -> tuple[BatchSummary, ...] | Failed:
        catalog = await wait_for(items, _pick_greeting)
        return catalog if isinstance(catalog, Failed) else catalog.batches

    return await exchange(connection, link, client, HELLO_ID, ask)


type Say = Callable[[str], None]


async def start_and_follow(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec, say: Say
) -> Finished | Failed:
    async def ask(items: asyncio.Queue[Item]) -> Finished | Failed:
        greeted = await wait_for(items, _pick_greeting)
        if isinstance(greeted, Failed):
            return greeted
        await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
        started = await _wait_for_start(items, spec.name)
        if isinstance(started, Failed):
            return started
        outcome, last = started
        say(word_accepted(spec, outcome))
        return await follow(items, spec.name, last, say)

    return await exchange(connection, link, client, HELLO_ID, ask)


async def _wait_for_start(
    items: asyncio.Queue[Item], name: str
) -> tuple[Started | BatchUpdate, BatchSummary | None] | Failed:
    last: BatchSummary | None = None
    while True:
        picked: Started | BatchUpdate | BatchSummary | Failed = await wait_for(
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
        catalog = await wait_for(items, _pick_greeting)
        if isinstance(catalog, Failed):
            return catalog
        batch = find_batch(catalog.batches, name)
        if batch is None:
            return Failed(word_unknown_batch(name))
        for line in word_batch_detail(batch):
            say(line)
        return await follow(items, name, batch, say)

    return await exchange(connection, link, client, HELLO_ID, ask)


async def follow(
    items: asyncio.Queue[Item], name: str, last: BatchSummary | None, say: Say
) -> Finished | Failed:
    while last is None or last.state != "finished":
        batch = await wait_for(items, partial(pick_change, name=name))
        if isinstance(batch, Failed):
            return batch
        for line in word_changes(last, batch):
            say(line)
        last = batch
    say(word_finished(last))
    return Finished()
