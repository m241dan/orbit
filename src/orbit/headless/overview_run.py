import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Protocol

from orbit.execution.cancelling import stop_all
from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_progress import (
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
    """The port a headless job talks to a control plane through: it takes commands, each in its
    envelope, and streams events; ``send`` raises :class:`NotConnected` while the link is down."""

    async def send(self, envelope: CommandEnvelope, /) -> None: ...

    def events(self) -> AsyncIterator[EventEnvelope]: ...


@dataclass(frozen=True)
class OverviewRun:
    repository: str
    start: RunStart
    client: str
    say: Callable[[str], None]
    interrupted: asyncio.Event
    link: Link | None = None
    bundling: Bundling = "none"


async def write_overview(connection: Connection, run: OverviewRun) -> Outcome:
    """How writing the overview through ``connection`` ended; a command that can't be sent, as the
    link is down, fails it."""
    items: asyncio.Queue[Item] = asyncio.Queue()
    if run.link is not None:
        run.link.watch(items.put_nowait)
    helpers = (
        asyncio.create_task(pump_events(connection, items.put_nowait)),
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
    step = begin(run.repository, run.start, run.client, run.bundling)
    await _carry_out(connection, run.say, step)
    while step.outcome is None:
        step = take(step.state, await items.get())
        await _carry_out(connection, run.say, step)
    return step.outcome


async def _carry_out(connection: Connection, say: Callable[[str], None], step: Next) -> None:
    for line in step.lines:
        say(line)
    for command in step.commands:
        await connection.send(CommandEnvelope(command_id=name_command(command), payload=command))


async def pump_events(connection: Connection, put: Callable[[EventEnvelope | None], None]) -> None:
    """Put each event ``connection`` brings with ``put``, then ``None`` once they end, however
    they do."""
    try:
        async for envelope in connection.events():
            put(envelope)
    except ProtocolError:
        pass
    finally:
        put(None)


async def _pass_interrupt(interrupted: asyncio.Event, items: asyncio.Queue[Item]) -> None:
    await interrupted.wait()
    items.put_nowait(Interrupt())
