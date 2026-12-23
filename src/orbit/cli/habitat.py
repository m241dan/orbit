import asyncio
from pathlib import Path
from typing import Annotated

import typer

from orbit import __version__
from orbit.cli.backend import resolve_workspace
from orbit.cli.joined import close_after, fail, follow_detaching, join
from orbit.cli.options import ConfigDirOption, StateDirOption
from orbit.headless.exchange_progress import Failed
from orbit.headless.habitat_progress import (
    CONFIRMED,
    DETACHED,
    exit_code,
    word_habitats,
)
from orbit.headless.habitat_run import build_habitat, confirm_habitat, read_habitats

NEEDS_SERVE = "orbit habitat needs a running orbit serve; start one with orbit serve."
CLIENT = f"orbit-habitat {__version__}"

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
    client = join(ctx, state, config_dir, NEEDS_SERVE)
    habitats = asyncio.run(close_after(client, read_habitats(client, client, CLIENT, name)))
    if isinstance(habitats, Failed):
        fail(habitats.message)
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
    client = join(ctx, state, config_dir, NEEDS_SERVE)
    building = build_habitat(client, client, CLIENT, name, typer.echo)
    outcome = follow_detaching(client, building, DETACHED)
    if isinstance(outcome, Failed):
        fail(outcome.message)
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
    client = join(ctx, state, config_dir, NEEDS_SERVE)
    outcome = asyncio.run(
        close_after(client, confirm_habitat(client, client, CLIENT, name, typer.echo))
    )
    if isinstance(outcome, Failed):
        fail(outcome.message)
    typer.echo(CONFIRMED)


def _name_workspace(workspace: str) -> str:
    path = Path(workspace)
    return str(resolve_workspace(path)) if path.expanduser().is_dir() else workspace
