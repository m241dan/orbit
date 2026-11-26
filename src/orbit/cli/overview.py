"""orbit overview: the project's overview written by the orbit running here, or by one run here
for it."""

import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Annotated, Protocol

import typer

from orbit import __version__
from orbit.agent import resolve_config_dir, resolve_state_dir
from orbit.cli.backend import _Backend, _backend, _Directories, _in_process, _workspace
from orbit.cli.errors import _configured, _exit_on
from orbit.cli.joining import (
    LOCAL_ERRORS,
    ClientFiles,
    Discovered,
    discover_control_plane,
    joined_client,
    joining_for,
)
from orbit.cli.options import ConfigDirOption, StateDirOption, WorkspaceOption
from orbit.client import HandshakeRefused, TokenRejected, messages
from orbit.execution.threads import ThreadedSession
from orbit.headless.overview_progress import (
    OVERVIEW_SESSION,
    Committing,
    ExitCode,
    Outcome,
    RunStart,
    exit_code,
)
from orbit.headless.overview_run import Connection, OverviewRun, write_overview
from orbit.protocol import CommandEnvelope, EventEnvelope, Link

CLIENT = f"orbit-overview {__version__}"
"""What ``orbit overview`` greets a control plane as."""

NO_COMMIT_HANDED = "--no-commit can't be handed to the running orbit; stop it or drop --no-commit."
"""Why ``orbit overview --no-commit`` refused to hand the overview to the orbit running here."""

NoCommitOption = Annotated[
    bool,
    typer.Option(
        "--no-commit",
        help="Write the overview into the working tree, uncommitted, with orbit run here (refused"
        " while an orbit serve is running here).",
    ),
]


def update(
    ctx: typer.Context,
    workspace: WorkspaceOption = Path("."),
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
    no_commit: NoCommitOption = False,
) -> None:
    """Write or update the project's overview, docs/overview.html, and wait until it's done.

    When an orbit serve is running here, it hands the overview trigger to that orbit, in its
    open session; otherwise it runs orbit here, in a new session named overview, kept like any.
    With ``no_commit`` it runs orbit here without a worktree, so the page is written into the
    working tree uncommitted, and refuses to hand it to an orbit serve running here.
    It prints each step of the overview writer's task, then where the page landed, or why it
    didn't. Exits with status 0 once the overview landed, or was written in place outside git or
    with ``no_commit``, 1 if it failed, couldn't land or couldn't be handed over, and 130 when
    interrupted with Ctrl+C, which stops the writer, its work kept.
    """
    user_config = resolve_config_dir(config_dir, os.environ)
    state = resolve_state_dir(state, os.environ)
    root = _workspace(workspace)
    committing: Committing = "no_commit" if no_commit else "commit"
    found = _find_running_orbit(state, user_config)
    if found is None:
        outcome = _run_here(_Directories(root, state, user_config), committing)
    else:
        outcome = _write_handed_off(ctx, found, user_config, root, committing)
    raise typer.Exit(exit_code(outcome))


def _write_handed_off(
    ctx: typer.Context, found: Discovered, config_dir: Path, root: Path, committing: Committing
) -> Outcome:
    """How writing the overview of the workspace at ``root``, handed to the orbit ``found``
    running here, joined with what the config directory ``config_dir`` holds, ended.

    Exits with status 1, sending nothing, if ``committing`` asks for the work uncommitted.
    """
    if committing == "no_commit":
        typer.echo(NO_COMMIT_HANDED, err=True)
        raise typer.Exit(ExitCode.FAILED)
    client = joined_client(found.url, joining_for(ctx, found.files, config_dir, None))
    return asyncio.run(_write_through(client, client, root, "leave", committing))


def _find_running_orbit(state: Path, config_dir: Path) -> Discovered | None:
    """The orbit serve running on the ``state`` directory, as :func:`discover_control_plane` finds
    it, shown what the config directory ``config_dir`` holds; none if there's none.

    Exits with status 2 if the token, the user config, the CA or the client certificate can't be
    used, the control plane turns the token away, or refuses the handshake.
    """
    given = ClientFiles()
    refused = messages.LOCAL_TOKEN_REFUSED.format(path=given.token_path(config_dir))
    with (
        _exit_on(TokenRejected, message=lambda _: refused),
        _exit_on(HandshakeRefused, *LOCAL_ERRORS),
    ):
        return _configured(lambda: discover_control_plane(state, given, config_dir))


def _run_here(directories: _Directories, committing: Committing) -> Outcome:
    """How writing the overview with orbit run here, over the workspace in ``directories``, in a
    new session named overview, ended, its work kept as ``committing`` says: without a worktree,
    so in the working tree uncommitted, for ``no_commit``.

    Exits with status 2 if the workspace can't be opened.
    """
    # Only warnings, as orbit serve logs, between the lines the run prints.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # No reviews: they'd start as the work lands, and be cut short as the command exits.
    flags = _Backend(
        model=None,
        tools=None,
        web=None,
        worktree=committing == "commit",
        review=False,
        usage=True,
        new=True,
        name=OVERVIEW_SESSION,
    )
    with _in_process(flags, directories, pick_session=False, make=_backend) as backend:
        threaded = ThreadedSession[CommandEnvelope, EventEnvelope](backend.build)
        written = _write_through(threaded, None, directories.root, "start", committing)
        return asyncio.run(written)


class _Closing(Connection, Protocol):
    """A connection to a control plane, closed once done with."""

    async def close(self) -> None: ...


async def _write_through(
    connection: _Closing, link: Link | None, root: Path, start: RunStart, committing: Committing
) -> Outcome:
    """How writing the overview of the workspace at ``root`` through ``connection``, told how its
    ``link`` to a control plane in another process stands, if it has one, starting the run its
    task waits in as ``start`` says and keeping its work as ``committing`` says, ended, its lines
    printed; Ctrl+C interrupts it, and the connection is closed after."""
    interrupted = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, interrupted.set)
    run = OverviewRun(str(root), start, CLIENT, typer.echo, interrupted, link, committing)
    try:
        return await write_overview(connection, run)
    finally:
        loop.remove_signal_handler(signal.SIGINT)
        await connection.close()
