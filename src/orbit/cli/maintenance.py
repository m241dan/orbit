"""The commands that look after orbit: its version, database and token."""

import asyncio
import os
from pathlib import Path
from typing import Annotated

import typer

from orbit import __version__
from orbit.agent import (
    HabitatRuntime,
    Purged,
    PurgeRefused,
    SqliteStore,
    StoreError,
    TokenError,
    TokenFile,
    TokenOutcome,
    forget_workspace,
    resolve_config_dir,
    resolve_state_dir,
    word_forgotten,
)
from orbit.cli.backend import build_habitat_runtime, load_user_config
from orbit.cli.errors import exit_on
from orbit.cli.options import ConfigDirOption, StateDirOption


def version() -> None:
    """Show the installed version."""
    typer.echo(__version__)


def backup(
    path: Annotated[Path, typer.Argument(help="The file to write the backup to.")],
    force: Annotated[bool, typer.Option("--force", help="Replace PATH if it exists.")] = False,
    state: StateDirOption = None,
) -> None:
    """Back up the database of saved sessions to PATH, safely even while orbit runs."""
    target = path.expanduser().absolute()
    if target.exists() and not force:
        typer.echo(f"{target} already exists; pass --force to replace it.", err=True)
        raise typer.Exit(2)
    with exit_on(StoreError):
        asyncio.run(_backed_up(resolve_state_dir(state, os.environ), target))
    typer.echo(f"Backed up orbit's database to {target}.")


async def _backed_up(state: Path, target: Path) -> None:
    """Back up the database in ``state`` to ``target``, registering and importing nothing."""
    store = await SqliteStore.open_for_backup(state)
    try:
        await store.backup(target)
    finally:
        await store.close()


def forget(
    workspace: Annotated[
        str, typer.Argument(metavar="PATH", help="The workspace's directory, or its id.")
    ],
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Delete everything orbit keeps of the workspace at PATH: its saved sessions and their
    events, its session locks and fallback files, its uploads (its .orbit/uploads/,
    and nothing else of its .orbit/), for a clone orbit made, its directory, and, with habitats
    on, its images in the habitat runner."""
    state_dir = resolve_state_dir(state, os.environ)
    user = load_user_config(resolve_config_dir(config_dir, os.environ))
    runtime = build_habitat_runtime(user.habitats)
    with exit_on(PurgeRefused, StoreError, OSError):
        purged = asyncio.run(_forgotten(state_dir, workspace, runtime))
    typer.echo(word_forgotten(purged))


async def _forgotten(state: Path, key: str, runtime: HabitatRuntime | None) -> Purged:
    """Purge the workspace whose path or id is ``key`` from the store in ``state``, and its
    images from the habitat ``runtime``, if any, as :func:`forget_workspace` does. Raises
    :class:`PurgeRefused` if there's none, a running ``orbit serve`` serves it, another orbit
    holds its lock or purging it would lose work."""
    store = await SqliteStore.open(state)
    try:
        return await forget_workspace(store, key, runtime)
    finally:
        await store.close()


def rotate(config_dir: ConfigDirOption = None) -> None:
    """Replace the token in your config directory with a new one; frontends connecting need
    the new token at once, while those connected stay until orbit serve restarts."""
    token_file = TokenFile(resolve_config_dir(config_dir, os.environ))
    with exit_on(TokenError):
        token_file.rotate()
    typer.echo(
        f"Rotated the token in {token_file.path}; frontends connecting need the new token,"
        " while those connected stay until orbit serve restarts."
    )


def ensure(config_dir: ConfigDirOption = None) -> None:
    """Make the token in your config directory unless there's one, leaving one there as it is,
    so the file exists before anything mounts it."""
    token_file = TokenFile(resolve_config_dir(config_dir, os.environ))
    with exit_on(TokenError):
        outcome = token_file.ensure()
    typer.echo(_word_ensured(outcome, token_file.path))


def _word_ensured(outcome: TokenOutcome, path: Path) -> str:
    """What's said once the token at ``path`` is ``outcome``: made or kept, never the token."""
    verb = "Made" if outcome is TokenOutcome.MADE else "Kept"
    return f"{verb} the token in {path}, the token frontends show orbit serve."
