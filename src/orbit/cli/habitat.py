"""The ``orbit habitat`` commands: saying the habitat of each workspace the running orbit serve
serves, building one there, following its build until it's proven or broken, and confirming the
change awaiting the owner there."""

import asyncio
import os
from collections.abc import Awaitable
from pathlib import Path
from typing import Annotated, NoReturn, Protocol

import typer

from orbit import __version__
from orbit.agent.api import resolve_config_dir, resolve_state_dir
from orbit.cli.backend import resolve_workspace
from orbit.cli.joining import joined_client, joining_for
from orbit.cli.options import ConfigDirOption, StateDirOption
from orbit.cli.overview import find_running_orbit
from orbit.headless.batch_progress import Failed
from orbit.headless.habitat_progress import (
    CONFIRMED,
    DETACHED,
    ExitCode,
    exit_code,
    word_habitats,
)
from orbit.headless.habitat_run import build_habitat, confirm_habitat, read_habitats
from orbit.headless.overview_run import Connection
from orbit.protocol import Link

NEEDS_SERVE = "orbit habitat needs a running orbit serve; start one with orbit serve."
CLIENT = f"orbit-habitat {__version__}"
"""What ``orbit habitat`` greets a control plane as."""

StatusWorkspaceArgument = Annotated[
    str | None,
    typer.Argument(
        metavar="WORKSPACE",
        help="The workspace to show, by its path or id; every one served if left out.",
        show_default=False,
    ),
]

BuildWorkspaceArgument = Annotated[
    str | None,
    typer.Argument(
        metavar="WORKSPACE",
        help="The workspace to build, by its path or id; the current directory's if left out.",
        show_default=False,
    ),
]


ConfirmWorkspaceArgument = Annotated[
    str | None,
    typer.Argument(
        metavar="WORKSPACE",
        help="The workspace to confirm in, by its path or id; the current directory's if left out.",
        show_default=False,
    ),
]


class _Joined(Connection, Link, Protocol):
    """A connection to a control plane in another process, closed once done with."""

    async def close(self) -> None: ...


def show_status(
    ctx: typer.Context,
    workspace: StatusWorkspaceArgument = None,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Show the habitat of each workspace the orbit serve running here serves, or of WORKSPACE.

    Each workspace gets its path, then its habitat's state, where its Dockerfile came from, the
    Dockerfile and its target, its digest, when it was last proven and the last lines of why it
    last failed, or "no habitat" when it has none, as when habitats are off. A change the habitat
    builder proposed that awaits confirmation gets a line naming its new hosts and verify steps,
    and a hint to confirm it with orbit habitat confirm.

    Exits with status 0 once shown. Exits with 1 if no orbit serve is running, it can't be
    asked, or it serves no workspace WORKSPACE.
    """
    name = None if workspace is None else _name_workspace(workspace)
    client = _join(ctx, state, config_dir)
    habitats = asyncio.run(_close_after(client, read_habitats(client, client, CLIENT, name)))
    if isinstance(habitats, Failed):
        _fail(habitats.message)
    for line in word_habitats(habitats, None):
        typer.echo(line)


def build(
    ctx: typer.Context,
    workspace: BuildWorkspaceArgument = None,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Build and prove the habitat of WORKSPACE on the orbit serve running here, and follow it.

    Each line of the build's progress is printed, its phase first, and each change of the
    habitat's state, until it's proven or broken, printing why.

    Exits with status 0 once the habitat is proven. Exits with 1 if no orbit serve is running,
    it refuses the build, saying why, the habitat breaks, or the connection is lost while
    following, and 130 when Ctrl+C stops following; the build carries on.
    """
    name = _name_workspace(workspace or ".")
    client = _join(ctx, state, config_dir)
    building = build_habitat(client, client, CLIENT, name, typer.echo)
    try:
        outcome = asyncio.run(_close_after(client, building))
    except KeyboardInterrupt:
        typer.echo(DETACHED)
        raise typer.Exit(ExitCode.INTERRUPTED) from None
    if isinstance(outcome, Failed):
        _fail(outcome.message)
    raise typer.Exit(exit_code(outcome))


def confirm(
    ctx: typer.Context,
    workspace: ConfirmWorkspaceArgument = None,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Confirm the habitat change awaiting the owner in WORKSPACE on the orbit serve running here.

    The change the habitat builder proposed is printed, its Dockerfile, new hosts, verify steps
    and notes, then confirmed exactly as printed, and its build starts; follow it with orbit
    habitat status.

    Exits with status 0 once confirmed. Exits with 1 if no orbit serve is running, or it refuses
    the confirmation, saying why, as when no change awaits or it changed meanwhile.
    """
    name = _name_workspace(workspace or ".")
    client = _join(ctx, state, config_dir)
    outcome = asyncio.run(
        _close_after(client, confirm_habitat(client, client, CLIENT, name, typer.echo))
    )
    if isinstance(outcome, Failed):
        _fail(outcome.message)
    typer.echo(CONFIRMED)


def _name_workspace(workspace: str) -> str:
    """The workspace ``workspace`` names: the top level of the project at it, if it's a
    directory here, else ``workspace`` as given, an id."""
    path = Path(workspace)
    return str(resolve_workspace(path)) if path.expanduser().is_dir() else workspace


def _join(ctx: typer.Context, state: Path | None, config_dir: Path | None) -> _Joined:
    """The connection to the orbit serve running on the ``state`` directory, joined with the
    flags in ``ctx`` and what the config directory ``config_dir`` holds.

    Exits with status 1 if none is running, and 2 if it can't be joined, as
    :func:`find_running_orbit` and :func:`joined_client` say.
    """
    user_config = resolve_config_dir(config_dir, os.environ)
    found = find_running_orbit(resolve_state_dir(state, os.environ), user_config)
    if found is None:
        _fail(NEEDS_SERVE)
    return joined_client(found.url, joining_for(ctx, found.files, user_config, None))


async def _close_after[T](client: _Joined, asking: Awaitable[T]) -> T:
    """What ``asking`` gives, with ``client`` closed after."""
    try:
        return await asking
    finally:
        await client.close()


def _fail(message: str) -> NoReturn:
    """Print ``message`` and exit with status 1."""
    typer.echo(message, err=True)
    raise typer.Exit(1)
