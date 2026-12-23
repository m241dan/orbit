import asyncio
from collections.abc import Callable
from functools import partial

from orbit.headless.exchange import Connection, exchange, wait_for
from orbit.headless.exchange_progress import Failed, Item, pick_catalog, pick_item
from orbit.headless.habitat_progress import (
    ATTACH_ID,
    BUILD_ID,
    CONFIRM_ID,
    HELLO_ID,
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
from orbit.protocol import (
    Attach,
    BuildHabitat,
    Command,
    CommandEnvelope,
    Link,
    WorkspaceEntry,
)

type Say = Callable[[str], None]

_pick_greeting = partial(pick_catalog, hello_id=HELLO_ID)


async def read_habitats(
    connection: Connection, link: Link | None, client: str, name: str | None
) -> tuple[WorkspaceHabitat, ...] | Failed:
    async def ask(items: asyncio.Queue[Item]) -> tuple[WorkspaceHabitat, ...] | Failed:
        catalog = await wait_for(items, _pick_greeting)
        if isinstance(catalog, Failed):
            return catalog
        named = find_named_workspaces(catalog.workspaces, name)
        if isinstance(named, Failed):
            return named
        return await _read_each(connection, items, named)

    return await exchange(connection, link, client, HELLO_ID, ask)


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
    await _send(connection, ATTACH_ID, Attach(workspace=entry.id, session=session))
    snapshot = await wait_for(items, pick_snapshot)
    if isinstance(snapshot, Failed):
        return snapshot
    return WorkspaceHabitat(entry, snapshot.habitat)


async def build_habitat(
    connection: Connection, link: Link | None, client: str, name: str, say: Say
) -> BuildOutcome:
    async def ask(items: asyncio.Queue[Item]) -> BuildOutcome:
        viewed = await _read_named(connection, items, name)
        if isinstance(viewed, Failed):
            return viewed
        workspace_id = viewed.entry.id
        await _send(connection, BUILD_ID, BuildHabitat(workspace_id=workspace_id))
        return await _follow(items, workspace_id, say)

    return await exchange(connection, link, client, HELLO_ID, ask)


async def confirm_habitat(
    connection: Connection, link: Link | None, client: str, name: str, say: Say
) -> Confirmed | Failed:
    async def ask(items: asyncio.Queue[Item]) -> Confirmed | Failed:
        viewed = await _read_named(connection, items, name)
        if isinstance(viewed, Failed):
            return viewed
        awaiting = None if viewed.habitat is None else viewed.habitat.awaiting
        for line in () if awaiting is None else word_confirming(awaiting):
            say(line)
        await _send(connection, CONFIRM_ID, make_confirmation(viewed.entry.id, awaiting))
        return await wait_for(items, pick_confirmation)

    return await exchange(connection, link, client, HELLO_ID, ask)


async def _read_named(
    connection: Connection, items: asyncio.Queue[Item], name: str
) -> WorkspaceHabitat | Failed:
    catalog = await wait_for(items, _pick_greeting)
    if isinstance(catalog, Failed):
        return catalog
    named = find_named_workspaces(catalog.workspaces, name)
    if isinstance(named, Failed):
        return named
    return await _read_one(connection, items, named[0])


async def _follow(items: asyncio.Queue[Item], workspace_id: str, say: Say) -> BuildOutcome:
    while True:
        followed = pick_item(await items.get(), lambda event: follow_build(event, workspace_id))
        if followed is None:
            continue
        if isinstance(followed, Failed):
            return followed
        for line in followed.lines:
            say(line)
        if followed.outcome is not None:
            return followed.outcome


async def _send(connection: Connection, command_id: str, command: Command) -> None:
    await connection.send(CommandEnvelope(command_id=command_id, payload=command))
