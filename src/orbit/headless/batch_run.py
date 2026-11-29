"""Starting, stopping, resuming and deleting a batch on a control plane, reading the batches it
keeps and following one, as ``orbit batch`` does: greeting it, then sending ``StartBatch``,
``StopBatch``, ``ResumeBatch`` or ``DeleteBatch``, or reading the ``Catalog``, and, following,
saying each change to the batch until it finishes."""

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
    Updated,
    pick_answer,
    pick_catalog,
    pick_change,
    pick_item,
    pick_start,
    tell_start_outcome,
    word_accepted,
)
from orbit.headless.batch_status import (
    find_batch,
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
from orbit.protocol.batches import BatchSpec, BatchSummary


async def start_batch(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec
) -> Started | Updated | Failed:
    """Whether the control plane ``connection`` reaches, told how its ``link`` stands, if it has
    one, accepted the batch ``spec``, greeting it as ``client``, starting it or updating the
    one of its name, as :func:`tell_start_outcome` says, or why not."""

    async def ask(items: asyncio.Queue[Item]) -> Started | Updated | Failed:
        return await _start(connection, items, spec)

    return await _exchange(connection, link, client, ask)


async def _start(
    connection: Connection, items: asyncio.Queue[Item], spec: BatchSpec
) -> Started | Updated | Failed:
    """What came of sending the batch ``spec`` once ``connection`` greets it, as
    :func:`tell_start_outcome` says of the batch of its name before and after, or why it failed."""
    greeted = await _wait_for(items, pick_catalog)
    if isinstance(greeted, Failed):
        return greeted
    await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
    after = await _wait_for_start(items, spec.name)
    if isinstance(after, Failed):
        return after
    return tell_start_outcome(find_batch(greeted.batches, spec.name), after, spec)


async def change_batch(
    connection: Connection,
    link: Link | None,
    client: str,
    command: StopBatch | ResumeBatch | DeleteBatch,
) -> Started | Failed:
    """Whether the control plane ``connection`` reaches, told how its ``link`` stands, if it has
    one, accepted ``command``, stopping, resuming or deleting one of its batches, greeting it as
    ``client``, or why not."""
    return await _send(connection, link, client, command)


async def _send(
    connection: Connection, link: Link | None, client: str, command: Command
) -> Started | Failed:
    """Whether the control plane ``connection`` reaches, told how its ``link`` stands, if it has
    one, accepted ``command``, sent once it has greeted it as ``client``, or why not."""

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
    """The batches the control plane ``connection`` reaches keeps, told how its ``link``
    stands, if it has one, greeting it as ``client``, or why they can't be read."""

    async def ask(items: asyncio.Queue[Item]) -> tuple[BatchSummary, ...] | Failed:
        catalog = await _wait_for(items, pick_catalog)
        return catalog if isinstance(catalog, Failed) else catalog.batches

    return await _exchange(connection, link, client, ask)


type Say = Callable[[str], None]
"""Prints a line."""


async def start_and_follow(
    connection: Connection, link: Link | None, client: str, spec: BatchSpec, say: Say
) -> Finished | Failed:
    """Whether the batch ``spec``, started on the control plane ``connection`` reaches, told how
    its ``link`` stands, if it has one, greeting it as ``client``, finished, saying with ``say``
    that it started, then each change to it, as :func:`follow` does, or why it failed."""

    async def ask(items: asyncio.Queue[Item]) -> Finished | Failed:
        greeted = await _wait_for(items, pick_catalog)
        if isinstance(greeted, Failed):
            return greeted
        before = find_batch(greeted.batches, spec.name)
        await connection.send(CommandEnvelope(command_id=START_ID, payload=StartBatch(spec=spec)))
        started = await _wait_for_start(items, spec.name)
        if isinstance(started, Failed):
            return started
        say(word_accepted(spec, tell_start_outcome(before, started, spec)))
        return await follow(items, spec.name, started, say)

    return await _exchange(connection, link, client, ask)


async def _wait_for_start(items: asyncio.Queue[Item], name: str) -> BatchSummary | Failed | None:
    """The batch ``name`` as the last change told in ``items`` before the control plane accepted
    it lists it, none if none did, or why it was refused, the link or the events ending first."""
    last: BatchSummary | None = None
    while True:
        picked: Started | BatchSummary | Failed = await _wait_for(
            items, partial(pick_start, name=name)
        )
        match picked:
            case Started():
                return last
            case Failed():
                return picked
            case _:
                last = picked


async def read_and_follow(
    connection: Connection, link: Link | None, client: str, name: str, say: Say
) -> Finished | Failed:
    """Whether the batch ``name`` the control plane ``connection`` reaches keeps, told how its
    ``link`` stands, if it has one, greeting it as ``client``, finished, saying with ``say`` its
    line and each of its repositories', then each change to it, as :func:`follow` does, or why it
    failed, as when there's no batch ``name``."""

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
    """Say with ``say`` a line for each repository of the batch ``name`` that changes, from
    ``last``, as the batches told in ``items`` change, until it's finished, then the line saying
    so; or why it can't be followed, as the link or the events ended, or the batch is gone."""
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
