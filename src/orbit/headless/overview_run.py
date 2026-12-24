import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from orbit.headless.bundle_progress import Bundling
from orbit.headless.exchange import Connection, listen
from orbit.headless.overview_progress import (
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
from orbit.protocol import CommandEnvelope, Link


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
    follow = partial(_follow_items, connection, run)
    pass_interrupt = partial(_pass_interrupt, run.interrupted)
    outcome: Outcome = await listen(connection, run.link, follow, (pass_interrupt,))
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


async def _pass_interrupt(interrupted: asyncio.Event, put: Callable[[Interrupt], None]) -> None:
    await interrupted.wait()
    put(Interrupt())
