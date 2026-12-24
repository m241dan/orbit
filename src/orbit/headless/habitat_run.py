import asyncio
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
    BuildOutcome,
    Confirmed,
    WorkspaceHabitat,
    find_named_workspaces,
    find_viewed_session,
    follow_build,
    make_confirmation,
    pick_confirmation,
    pick_snapshot,
    word_confirming,
)
from orbit.protocol import Attach, BuildHabitat, Catalog, WorkspaceEntry


async def read_habitats(
    channel: Channel, name: str | None
) -> tuple[WorkspaceHabitat, ...] | Failed:
    async def ask(
        catalog: Catalog, items: asyncio.Queue[Item]
    ) -> tuple[WorkspaceHabitat, ...] | Failed:
        named = find_named_workspaces(catalog.workspaces, name)
        if isinstance(named, Failed):
            return named
        return await _read_each(channel.connection, items, named)

    return await exchange(channel, ask)


async def _read_each(
    connection: Connection, items: asyncio.Queue[Item], entries: tuple[WorkspaceEntry, ...]
) -> tuple[WorkspaceHabitat, ...] | Failed:
    habitats: list[WorkspaceHabitat] = []
    for entry in entries:
        habitat = await _read_one(connection, items, entry)
        if isinstance(habitat, Failed):
            return habitat
        habitats.append(habitat)
    return tuple(habitats)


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
