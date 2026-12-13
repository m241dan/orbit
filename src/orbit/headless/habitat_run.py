"""Reading the habitats of the workspaces a control plane serves, and building one, as ``orbit
habitat`` does: greeting it, viewing each workspace asked about for its snapshot's habitat, or
viewing the one to build, sending ``BuildHabitat`` and saying each line of its progress and
change of state until it's proven or broken, or viewing the one whose awaiting change to
confirm, saying it and sending the ``ConfirmHabitat`` naming exactly it."""

import asyncio
from collections.abc import Awaitable, Callable

from orbit.execution.cancelling import stop_all
from orbit.headless.batch_progress import Failed, Item, pick_item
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
    pick_catalog,
    pick_confirmation,
    pick_snapshot,
    word_confirming,
)
from orbit.headless.overview_run import Connection, pump_events
from orbit.protocol import (
    PROTOCOL_VERSION,
    Attach,
    BuildHabitat,
    Command,
    CommandEnvelope,
    Event,
    Hello,
    Link,
    NotConnected,
    WorkspaceEntry,
)

type Say = Callable[[str], None]
"""Prints a line."""


async def read_habitats(
    connection: Connection, link: Link | None, client: str, name: str | None
) -> tuple[WorkspaceHabitat, ...] | Failed:
    """The habitats of the workspaces the control plane ``connection`` reaches serves, told how
    its ``link`` stands, if it has one, greeting it as ``client``: of each, or of those whose id
    or path is ``name``, if given; or why they can't be read."""

    async def ask(items: asyncio.Queue[Item]) -> tuple[WorkspaceHabitat, ...] | Failed:
        catalog = await _wait_for(items, pick_catalog)
        if isinstance(catalog, Failed):
            return catalog
        named = find_named_workspaces(catalog.workspaces, name)
        if isinstance(named, Failed):
            return named
        return await _read_each(connection, items, named)

    return await _exchange(connection, link, client, ask)


async def _read_each(
    connection: Connection, items: asyncio.Queue[Item], entries: tuple[WorkspaceEntry, ...]
) -> tuple[WorkspaceHabitat, ...] | Failed:
    """The habitat of each workspace ``entries`` list, viewed in turn through ``connection``,
    as what comes in ``items`` tells it; or why one can't be viewed."""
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
    """The habitat of the workspace ``entry`` lists, as the snapshot of one of its sessions
    viewed through ``connection`` carries it, as what comes in ``items`` tells it; none if it
    lists no session; or why it can't be viewed."""
    session = find_viewed_session(entry)
    if session is None:
        return WorkspaceHabitat(entry, None)
    await _send(connection, ATTACH_ID, Attach(workspace=entry.id, session=session))
    snapshot = await _wait_for(items, pick_snapshot)
    if isinstance(snapshot, Failed):
        return snapshot
    return WorkspaceHabitat(entry, snapshot.habitat)


async def build_habitat(
    connection: Connection, link: Link | None, client: str, name: str, say: Say
) -> BuildOutcome:
    """How building the habitat of the workspace whose id or path is ``name``, on the control
    plane ``connection`` reaches, told how its ``link`` stands, if it has one, greeting it as
    ``client``, ended, saying with ``say`` each line of its progress and change of state, as
    :func:`follow_build` does; or why it couldn't be asked for or followed."""

    async def ask(items: asyncio.Queue[Item]) -> BuildOutcome:
        viewed = await _read_named(connection, items, name)
        if isinstance(viewed, Failed):
            return viewed
        workspace_id = viewed.entry.id
        await _send(connection, BUILD_ID, BuildHabitat(workspace_id=workspace_id))
        return await _follow(items, workspace_id, say)

    return await _exchange(connection, link, client, ask)


async def confirm_habitat(
    connection: Connection, link: Link | None, client: str, name: str, say: Say
) -> Confirmed | Failed:
    """Whether the change awaiting confirmation in the workspace whose id or path is ``name``,
    on the control plane ``connection`` reaches, told how its ``link`` stands, if it has one,
    greeting it as ``client``, was confirmed, saying it first with ``say``, as
    :func:`word_confirming` does, and sending exactly it, or nothing when none awaits; or why it
    couldn't be confirmed, as its refusal says."""

    async def ask(items: asyncio.Queue[Item]) -> Confirmed | Failed:
        viewed = await _read_named(connection, items, name)
        if isinstance(viewed, Failed):
            return viewed
        awaiting = None if viewed.habitat is None else viewed.habitat.awaiting
        for line in () if awaiting is None else word_confirming(awaiting):
            say(line)
        await _send(connection, CONFIRM_ID, make_confirmation(viewed.entry.id, awaiting))
        return await _wait_for(items, pick_confirmation)

    return await _exchange(connection, link, client, ask)


async def _read_named(
    connection: Connection, items: asyncio.Queue[Item], name: str
) -> WorkspaceHabitat | Failed:
    """The habitat of the first workspace whose id or path is ``name``, once the catalog comes,
    viewed through ``connection`` as what comes in ``items`` tells it; or why it can't be."""
    catalog = await _wait_for(items, pick_catalog)
    if isinstance(catalog, Failed):
        return catalog
    named = find_named_workspaces(catalog.workspaces, name)
    if isinstance(named, Failed):
        return named
    return await _read_one(connection, items, named[0])


async def _follow(items: asyncio.Queue[Item], workspace_id: str, say: Say) -> BuildOutcome:
    """How the build of the workspace ``workspace_id``'s habitat ended, saying with ``say``
    the lines :func:`follow_build` makes of what comes in ``items``; or why it can't be
    followed, as the link or the events ended."""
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
    """Send ``command`` through ``connection`` as ``command_id``."""
    await connection.send(CommandEnvelope(command_id=command_id, payload=command))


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
        await _send(connection, HELLO_ID, hello)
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
