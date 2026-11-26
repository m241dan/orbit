"""Writing the project's overview through a control plane, as ``orbit overview`` does: firing the
overview trigger in the session it views, saying each step of the writer's task as it goes, and
ending as it ends, or stopping it on the user's Ctrl+C."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Protocol

from orbit.execution.cancelling import stop_all
from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_progress import (
    Committing,
    Failed,
    Interrupt,
    Item,
    Next,
    Outcome,
    RunStart,
    begin,
    name_command,
    take,
    word_outcome,
)
from orbit.protocol import CommandEnvelope, EventEnvelope, Link, NotConnected, ProtocolError


class Connection(Protocol):
    """The port ``orbit overview`` talks to a control plane through: it takes commands, each in
    its envelope, and streams events."""

    async def send(self, envelope: CommandEnvelope, /) -> None: ...

    def events(self) -> AsyncIterator[EventEnvelope]: ...


@dataclass(frozen=True)
class OverviewRun:
    """How ``orbit overview`` runs: on the workspace at ``repository``, starting the run its task
    waits in as ``start`` says, greeting the control plane as ``client``, printing each line with
    ``say``, interrupted once ``interrupted`` is set, told how its connection's ``link`` stands,
    if it has one, to a control plane in another process, keeping the writer's work as
    ``committing`` says, and bootstrapping the docs bundle first as ``bundling`` says."""

    repository: str
    start: RunStart
    client: str
    say: Callable[[str], None]
    interrupted: asyncio.Event
    link: Link | None = None
    committing: Committing = "commit"
    bundling: Bundling = "none"


async def write_overview(connection: Connection, run: OverviewRun) -> Outcome:
    """How writing the overview through ``connection``, as ``run`` says, ended, its lines said as
    it went, the last saying how it ended; a command that can't be sent, as the link is down,
    fails it."""
    items: asyncio.Queue[Item] = asyncio.Queue()
    if run.link is not None:
        run.link.watch(items.put_nowait)
    helpers = (
        asyncio.create_task(_pump_events(connection, items)),
        asyncio.create_task(_pass_interrupt(run.interrupted, items)),
    )
    try:
        outcome = await _follow_items(connection, run, items)
    except NotConnected as exc:
        outcome = Failed(str(exc))
    finally:
        await stop_all(helpers)
    run.say(word_outcome(outcome))
    return outcome


async def _follow_items(
    connection: Connection, run: OverviewRun, items: asyncio.Queue[Item]
) -> Outcome:
    """How following what comes in ``items`` ended, as the overview's domain rules decide, from
    greeting the control plane on, carrying out each decision through ``connection`` and saying
    its lines as ``run`` says."""
    step = begin(run.repository, run.start, run.client, run.committing, run.bundling)
    await _carry_out(connection, run.say, step)
    while step.outcome is None:
        step = take(step.state, await items.get())
        await _carry_out(connection, run.say, step)
    return step.outcome


async def _carry_out(connection: Connection, say: Callable[[str], None], step: Next) -> None:
    """Say ``step``'s lines with ``say``, then send its commands through ``connection``, in
    order."""
    for line in step.lines:
        say(line)
    for command in step.commands:
        await connection.send(CommandEnvelope(command_id=name_command(command), payload=command))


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


async def _pass_interrupt(interrupted: asyncio.Event, items: asyncio.Queue[Item]) -> None:
    """Put the user's Ctrl+C in ``items`` once ``interrupted`` is set."""
    await interrupted.wait()
    items.put_nowait(Interrupt())
