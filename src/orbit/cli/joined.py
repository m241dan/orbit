import asyncio
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, Protocol

import typer

from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.errors import exit_on, read_configured
from orbit.cli.joining import (
    LOCAL_ERRORS,
    ClientFiles,
    Discovered,
    discover_control_plane,
    joined_client,
    joining_for,
    named_target,
    refuse_state_dir,
)
from orbit.client import HandshakeRefused, TokenRejected, messages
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
    and ``config_dir``, saying ``needs_serve`` when there's none, as the client ``client``."""

    ctx: typer.Context
    state: Path | None
    config_dir: Path | None
    needs_serve: str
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
    return join(asking.ctx, asking.state, asking.config_dir, asking.needs_serve)


def _settle[T](outcome: T | Failed) -> T:
    if isinstance(outcome, Failed):
        fail(outcome.message)
    return outcome


def join(
    ctx: typer.Context, state: Path | None, config_dir: Path | None, needs_serve: str
) -> Joined:
    user_config = resolve_config_dir(config_dir, os.environ)
    found = find_local_orbit(resolve_state_dir(state, os.environ), user_config)
    if found is None:
        fail(needs_serve)
    return join_found(ctx, found, user_config)


def join_found(ctx: typer.Context, found: Discovered, config_dir: Path) -> Joined:
    """The client joined to the ``found`` control plane; exits with status 2 as
    :func:`joined_client` does."""
    return joined_client(found.url, joining_for(ctx, found.files, config_dir, None))


@dataclass(frozen=True)
class Seeking:
    """Which control plane a command seeks: the one ``connect`` or ``remote`` names, showing it
    ``given``, or else the orbit serve running here, saying ``token_refused`` if it turns the
    token away."""

    connect: str | None
    remote: str | None
    given: ClientFiles
    token_refused: str


def find_named_or_local(
    ctx: typer.Context, state: Path | None, config_dir: Path, seeking: Seeking
) -> Discovered | None:
    """The control plane ``seeking`` names, or else the orbit serve running on the ``state``
    directory; none if it names none and none is running. Exits with status 2 as
    :func:`named_target` and :func:`find_running_orbit` do, or if --state-dir was given beside
    --connect or --remote."""
    target = named_target(seeking.connect, seeking.remote, config_dir, seeking.given)
    if target is None:
        local_state = resolve_state_dir(state, os.environ)
        return find_running_orbit(local_state, config_dir, seeking.given, seeking.token_refused)
    refuse_state_dir(ctx, target.flag)
    return Discovered(target.url, target.files)


def find_local_orbit(state: Path, config_dir: Path) -> Discovered | None:
    """The orbit serve running on the ``state`` directory, joined with the default client files;
    none if there's none. Exits with status 2 as :func:`find_running_orbit` does."""
    return find_running_orbit(
        state, config_dir, ClientFiles(), messages.LOCAL_TOKEN_REFUSED_JOIN_ONLY
    )


def find_running_orbit(
    state: Path,
    config_dir: Path,
    given: ClientFiles,
    token_refused: str,
) -> Discovered | None:
    """The orbit serve running on the ``state`` directory, joined with the ``given`` files; none
    if there's none. Exits with status 2 if the token, the user config, the CA or the client
    certificate can't be used, the control plane turns the token away, saying
    ``token_refused`` with the token's path, or refuses the handshake."""
    refused = token_refused.format(path=given.token_path(config_dir))
    with (
        exit_on(TokenRejected, message=lambda _: refused),
        exit_on(HandshakeRefused, *LOCAL_ERRORS),
    ):
        return read_configured(lambda: discover_control_plane(state, given, config_dir))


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
