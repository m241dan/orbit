import asyncio
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import typer

from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.errors import fail
from orbit.cli.finding import FoundControlPlane, find_local_control_plane
from orbit.cli.joining import joined_client, joining_for
from orbit.headless.exchange import Connection
from orbit.headless.exchange_progress import INTERRUPTED_EXIT, Failed
from orbit.protocol import Link


class Closing(Connection, Protocol):
    async def close(self) -> None: ...


class Joined(Closing, Link, Protocol):
    pass


type Job[T, *Ts] = Callable[[Connection, Link, str, *Ts], Awaitable[T | Failed]]


@dataclass(frozen=True)
class Asking:
    """Where and as whom a command asks: the running orbit serve found from ``ctx``, ``state``
    and ``config_dir``, saying ``no_serve`` when there's none, as the client ``client``."""

    ctx: typer.Context
    state: Path | None
    config_dir: Path | None
    no_serve: str
    client: str


def ask_joined[T, *Ts](asking: Asking, job: Job[T, *Ts], *args: *Ts) -> T:
    """The outcome of ``job`` run on the joined client, as connection and link, and ``args``; on
    :class:`Failed` exits with status 1 saying why, the client closed either way."""
    client = _join_for(asking)
    return _settle(asyncio.run(close_after(client, job(client, client, asking.client, *args))))


def follow_joined[T, *Ts](asking: Asking, detached: str, job: Job[T, *Ts], *args: *Ts) -> T:
    """The outcome of ``job`` run as :func:`ask_joined` runs it; Ctrl+C prints ``detached`` and
    exits with status 130."""
    client = _join_for(asking)
    following = job(client, client, asking.client, *args)
    return _settle(follow_detaching(client, following, detached))


def _join_for(asking: Asking) -> Joined:
    return join(asking.ctx, asking.state, asking.config_dir, asking.no_serve)


def _settle[T](outcome: T | Failed) -> T:
    if isinstance(outcome, Failed):
        fail(outcome.message)
    return outcome


def join(ctx: typer.Context, state: Path | None, config_dir: Path | None, no_serve: str) -> Joined:
    user_config = resolve_config_dir(config_dir, os.environ)
    found = find_local_control_plane(resolve_state_dir(state, os.environ), user_config)
    if found is None:
        fail(no_serve)
    return join_found(ctx, found, user_config)


def join_found(ctx: typer.Context, found: FoundControlPlane, config_dir: Path) -> Joined:
    """The client joined to the ``found`` control plane; exits with status 2 as
    :func:`joined_client` does."""
    return joined_client(found.url, joining_for(ctx, found.files, config_dir, None))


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
