import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from orbit.headless.bundle_progress import Bundling
from orbit.headless.exchange import Connection, Greeting, Say, exchange, send_command
from orbit.headless.overview_progress import (
    CLOSED,
    HELLO_ID,
    Interrupt,
    Item,
    Next,
    Outcome,
    RunStart,
    begin,
    name_command,
    settle_outcome,
    take,
    word_outcome,
)
from orbit.protocol import Catalog, Link


@dataclass(frozen=True)
class OverviewRun:
    repository: str
    start: RunStart
    client: str
    say: Say
    interrupted: asyncio.Event
    link: Link | None = None
    bundling: Bundling = "none"


async def write_overview(connection: Connection, run: OverviewRun) -> Outcome:
    """How writing the overview through ``connection`` ended; a command that can't be sent, as the
    link is down, fails it."""
    follow = partial(_follow_items, connection, run)
    pass_interrupt = partial(_pass_interrupt, run.interrupted)
    greeting = Greeting(run.client, HELLO_ID, CLOSED)
    ended: Outcome | Interrupt = await exchange(
        connection, run.link, greeting, follow, (pass_interrupt,)
    )
    outcome = settle_outcome(ended)
    run.say(word_outcome(outcome))
    return outcome


async def _follow_items(
    connection: Connection, run: OverviewRun, catalog: Catalog, items: asyncio.Queue[Item]
) -> Outcome:
    step = begin(run.repository, run.start, catalog, run.bundling)
    await _carry_out(connection, run.say, step)
    while step.outcome is None:
        step = take(step.state, await items.get())
        await _carry_out(connection, run.say, step)
    return step.outcome


async def _carry_out(connection: Connection, say: Say, step: Next) -> None:
    for line in step.lines:
        say(line)
    for command in step.commands:
        await send_command(connection, name_command(command), command)


async def _pass_interrupt(interrupted: asyncio.Event, put: Callable[[Interrupt], None]) -> None:
    await interrupted.wait()
    put(Interrupt())
