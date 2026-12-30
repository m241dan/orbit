import asyncio
from collections.abc import Awaitable, Callable
from functools import partial

from orbit.headless.exchange import (
    Channel,
    Connection,
    Say,
    exchange,
    say_lines,
    send_command,
    wait_for,
)
from orbit.headless.exchange_progress import Failed, Item
from orbit.headless.habitat_progress import (
    ATTACH_ID,
    BUILD_ID,
    CONFIRM_ID,
    MEMORY_ID,
    BuildOutcome,
    Confirmed,
    WorkspaceHabitat,
    WorkspaceMemory,
    find_named_workspaces,
    find_viewed_session,
    follow_build,
    make_confirmation,
    pick_confirmation,
    pick_memory_use,
    pick_snapshot,
    word_confirming,
)
from orbit.protocol import Attach, BuildHabitat, Catalog, ReadMemoryUse, WorkspaceEntry


async def read_habitats(
    channel: Channel, name: str | None
) -> tuple[WorkspaceHabitat, ...] | Failed:
    async def ask(
        catalog: Catalog, items: asyncio.Queue[Item]
    ) -> tuple[WorkspaceHabitat, ...] | Failed:
        named = find_named_workspaces(catalog.workspaces, name)
        if isinstance(named, Failed):
            return named
        return await _read_each(named, partial(_read_one, channel.connection, items))

    return await exchange(channel, ask)


async def read_memory_uses(
    channel: Channel, name: str | None
) -> tuple[WorkspaceMemory, ...] | Failed:
    async def ask(
        catalog: Catalog, items: asyncio.Queue[Item]
    ) -> tuple[WorkspaceMemory, ...] | Failed:
        named = find_named_workspaces(catalog.workspaces, name)
        if isinstance(named, Failed):
            return named
        return await _read_each(named, partial(_read_memory_use, channel.connection, items))

    return await exchange(channel, ask)


async def _read_each[T](
    entries: tuple[WorkspaceEntry, ...],
    read: Callable[[WorkspaceEntry], Awaitable[T | Failed]],
) -> tuple[T, ...] | Failed:
    shown: list[T] = []
    for entry in entries:
        each = await read(entry)
        if isinstance(each, Failed):
            return each
        shown.append(each)
    return tuple(shown)


async def _read_one(
    connection: Connection, items: asyncio.Queue[Item], entry: WorkspaceEntry
) -> WorkspaceHabitat | Failed:
    session = find_viewed_session(entry)
    if session is None:
        return WorkspaceHabitat(entry, None)
    await send_command(connection, ATTACH_ID, Attach(workspace=entry.id, session=session))
    snapshot = await wait_for(items, pick_snapshot)
    if isinstance(snapshot, Failed):
        return snapshot
    return WorkspaceHabitat(entry, snapshot.habitat)


async def _read_memory_use(
    connection: Connection, items: asyncio.Queue[Item], entry: WorkspaceEntry
) -> WorkspaceMemory | Failed:
    await send_command(connection, MEMORY_ID, ReadMemoryUse(workspace_id=entry.id))
    use = await wait_for(items, partial(pick_memory_use, workspace_id=entry.id))
    if isinstance(use, Failed):
        return use
    return WorkspaceMemory(entry, use)


async def build_habitat(channel: Channel, name: str, say: Say) -> BuildOutcome:
    async def ask(catalog: Catalog, items: asyncio.Queue[Item]) -> BuildOutcome:
        viewed = await _read_named(channel.connection, catalog, items, name)
        if isinstance(viewed, Failed):
            return viewed
        workspace_id = viewed.entry.id
        await send_command(channel.connection, BUILD_ID, BuildHabitat(workspace_id=workspace_id))
        return await _follow(items, workspace_id, say)

    return await exchange(channel, ask)


async def confirm_habitat(channel: Channel, name: str, say: Say) -> Confirmed | Failed:
    async def ask(catalog: Catalog, items: asyncio.Queue[Item]) -> Confirmed | Failed:
        viewed = await _read_named(channel.connection, catalog, items, name)
        if isinstance(viewed, Failed):
            return viewed
        awaiting = None if viewed.habitat is None else viewed.habitat.awaiting
        say_lines(say, () if awaiting is None else word_confirming(awaiting))
        await send_command(
            channel.connection, CONFIRM_ID, make_confirmation(viewed.entry.id, awaiting)
        )
        return await wait_for(items, pick_confirmation)

    return await exchange(channel, ask)


async def _read_named(
    connection: Connection, catalog: Catalog, items: asyncio.Queue[Item], name: str
) -> WorkspaceHabitat | Failed:
    named = find_named_workspaces(catalog.workspaces, name)
    if isinstance(named, Failed):
        return named
    return await _read_one(connection, items, named[0])


async def _follow(items: asyncio.Queue[Item], workspace_id: str, say: Say) -> BuildOutcome:
    while True:
        followed = await wait_for(items, partial(follow_build, workspace_id=workspace_id))
        if isinstance(followed, Failed):
            return followed
        say_lines(say, followed.lines)
        if followed.outcome is not None:
            return followed.outcome
