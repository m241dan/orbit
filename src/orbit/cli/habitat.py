from pathlib import Path
from typing import Annotated, cast

import typer

from orbit import __version__
from orbit.cli.backend import resolve_workspace
from orbit.cli.finding import Targets, word_no_serve
from orbit.cli.joined import Asking, ask_joined, follow_joined
from orbit.cli.options import ConfigDirOption, StateDirOption
from orbit.headless.exchange import Greeting
from orbit.headless.habitat_progress import (
    CONFIRMED,
    DETACHED,
    HELLO_ID,
    Broken,
    Proven,
    exit_code,
    word_habitats,
    word_memory_uses,
)
from orbit.headless.habitat_run import (
    build_habitat,
    confirm_habitat,
    read_habitats,
    read_memory_uses,
)

NO_SERVE = word_no_serve("orbit habitat", Targets.LOCAL_ONLY)
CLIENT = f"orbit-habitat {__version__}"
GREETING = Greeting(CLIENT, HELLO_ID)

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
    habitats = ask_joined(
        Asking(state, config_dir, NO_SERVE, GREETING),
        read_habitats,
        name,
    )
    for line in word_habitats(habitats, None):
        typer.echo(line)


def show_memory(
    workspace: StatusWorkspaceArgument = None,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Show the memory each role uses in each workspace the orbit serve running here serves.

    Each workspace, or WORKSPACE alone, gets its path, then a row for each role with turns among
    the newest the store keeps: its number of turns, its typical (median) and highest use, the
    memory its latest turn held, or "no limit", and how many were killed for memory; or "no turns
    recorded". A size a role's turns are never killed at, staying well under it, may be lowered.

    Exits with status 0 once shown. Exits with 1 if no orbit serve is running, it can't be
    asked, or it serves no workspace WORKSPACE.
    """
    name = None if workspace is None else _name_workspace(workspace)
    memories = ask_joined(
        Asking(state, config_dir, NO_SERVE, GREETING),
        read_memory_uses,
        name,
    )
    for line in word_memory_uses(memories):
        typer.echo(line)


def build(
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
    outcome = cast(
        Proven | Broken,
        follow_joined(
            Asking(state, config_dir, NO_SERVE, GREETING),
            DETACHED,
            build_habitat,
            name,
            typer.echo,
        ),
    )
    raise typer.Exit(exit_code(outcome))


def confirm(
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
    ask_joined(
        Asking(state, config_dir, NO_SERVE, GREETING),
        confirm_habitat,
        name,
        typer.echo,
    )
    typer.echo(CONFIRMED)


def _name_workspace(workspace: str) -> str:
    path = Path(workspace)
    return str(resolve_workspace(path)) if path.expanduser().is_dir() else workspace
