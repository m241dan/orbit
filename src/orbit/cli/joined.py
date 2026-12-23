import asyncio
import os
from collections.abc import Awaitable
from pathlib import Path
from typing import NoReturn, Protocol

import typer

from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.joining import joined_client, joining_for
from orbit.cli.overview import find_running_orbit
from orbit.headless.exchange import Connection
from orbit.headless.exchange_progress import INTERRUPTED_EXIT
from orbit.protocol import Link


class Joined(Connection, Link, Protocol):
    async def close(self) -> None: ...


def join(
    ctx: typer.Context, state: Path | None, config_dir: Path | None, needs_serve: str
) -> Joined:
    user_config = resolve_config_dir(config_dir, os.environ)
    found = find_running_orbit(resolve_state_dir(state, os.environ), user_config)
    if found is None:
        fail(needs_serve)
    return joined_client(found.url, joining_for(ctx, found.files, user_config, None))


def follow_detaching[T](client: Joined, following: Awaitable[T], detached: str) -> T:
    """The outcome of ``following``; Ctrl+C prints ``detached`` and exits with status 130, the
    client closed either way."""
    try:
        return asyncio.run(close_after(client, following))
    except KeyboardInterrupt:
        typer.echo(detached)
        raise typer.Exit(INTERRUPTED_EXIT) from None


async def close_after[T](client: Joined, asking: Awaitable[T]) -> T:
    try:
        return await asking
    finally:
        await client.close()


def fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(1)
