import asyncio
from functools import partial

from orbit.headless.batch_progress import (
    CHANGE_ID,
    START_ID,
    Changed,
    Finished,
    Started,
    pick_change,
    pick_change_answer,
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
from orbit.headless.exchange import Channel, Say, exchange, say_lines, send_command, wait_for
from orbit.headless.exchange_progress import Failed, Item
from orbit.protocol import Catalog, DeleteBatch, ResumeBatch, StartBatch, StopBatch
from orbit.protocol.batches import BatchSpec, BatchSummary, BatchUpdate, find_batch


async def start_batch(channel: Channel, spec: BatchSpec) -> Started | BatchUpdate | Failed:
    async def ask(_: Catalog, items: asyncio.Queue[Item]) -> Started | BatchUpdate | Failed:
        await send_command(channel.connection, START_ID, StartBatch(spec=spec))
        return await wait_for(items, pick_start_answer)

    return await exchange(channel, ask)


async def change_batch(
    channel: Channel, command: StopBatch | ResumeBatch | DeleteBatch
) -> Changed | Failed:
    async def ask(_: Catalog, items: asyncio.Queue[Item]) -> Changed | Failed:
        await send_command(channel.connection, CHANGE_ID, command)
        return await wait_for(items, pick_change_answer)

    return await exchange(channel, ask)


async def read_batches(channel: Channel) -> tuple[BatchSummary, ...] | Failed:
    async def ask(catalog: Catalog, _: asyncio.Queue[Item]) -> tuple[BatchSummary, ...]:
        return catalog.batches

    return await exchange(channel, ask)


async def start_and_follow(channel: Channel, spec: BatchSpec, say: Say) -> Finished | Failed:
    async def ask(_: Catalog, items: asyncio.Queue[Item]) -> Finished | Failed:
        await send_command(channel.connection, START_ID, StartBatch(spec=spec))
        started = await _wait_for_start(items, spec.name)
        if isinstance(started, Failed):
            return started
        outcome, last = started
        say(word_accepted(spec, outcome))
        return await follow(items, spec.name, last, say)

    return await exchange(channel, ask)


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


async def read_and_follow(channel: Channel, name: str, say: Say) -> Finished | Failed:
    async def ask(catalog: Catalog, items: asyncio.Queue[Item]) -> Finished | Failed:
        batch = find_batch(catalog.batches, name)
        if batch is None:
            return Failed(word_unknown_batch(name))
        say_lines(say, word_batch_detail(batch))
        return await follow(items, name, batch, say)

    return await exchange(channel, ask)


async def follow(
    items: asyncio.Queue[Item], name: str, last: BatchSummary | None, say: Say
) -> Finished | Failed:
    while last is None or last.state != "finished":
        batch = await wait_for(items, partial(pick_change, name=name))
        if isinstance(batch, Failed):
            return batch
        say_lines(say, word_changes(last, batch))
        last = batch
    say(word_finished(last))
    return Finished()
