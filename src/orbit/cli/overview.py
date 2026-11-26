"""orbit overview: the project's overview written by the orbit running here, or by one run here
for it."""

import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Protocol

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
    Outcome,
    RunStart,
    exit_code,
)
from orbit.headless.overview_run import Connection, OverviewRun, write_overview
from orbit.protocol import CommandEnvelope, EventEnvelope, Link

CLIENT = f"orbit-overview {__version__}"
"""What ``orbit overview`` greets a control plane as."""


def update(
    ctx: typer.Context,
    workspace: WorkspaceOption = Path("."),
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Write or update the project's overview, docs/overview.html, and wait until it's done.

    When an orbit serve is running here, it hands the overview trigger to that orbit, in its
    open session; otherwise it runs orbit here, in a new session named overview, kept like any.
    It prints each step of the overview writer's task, then where the page landed, or why it
    didn't. Exits with status 0 once the overview landed, or was written in place outside git,
    1 if it failed or couldn't land, and 130 when interrupted with Ctrl+C, which stops the
    writer, its work kept.
    """
    user_config = resolve_config_dir(config_dir, os.environ)
    state = resolve_state_dir(state, os.environ)
    root = _workspace(workspace)
    found = _find_running_orbit(state, user_config)
    if found is None:
        outcome = _run_here(_Directories(root, state, user_config))
    else:
        client = joined_client(found.url, joining_for(ctx, found.files, user_config, None))
        outcome = asyncio.run(_write_through(client, client, root, "leave"))
    raise typer.Exit(exit_code(outcome))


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


def _run_here(directories: _Directories) -> Outcome:
    """How writing the overview with orbit run here, over the workspace in ``directories``, in a
    new session named overview, ended.

    Exits with status 2 if the workspace can't be opened.
    """
    # Only warnings, as orbit serve logs, between the lines the run prints.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # No reviews: they'd start as the work lands, and be cut short as the command exits.
    flags = _Backend(
        model=None,
        tools=None,
        web=None,
        worktree=True,
        review=False,
        usage=True,
        new=True,
        name=OVERVIEW_SESSION,
    )
    with _in_process(flags, directories, pick_session=False, make=_backend) as backend:
        threaded = ThreadedSession[CommandEnvelope, EventEnvelope](backend.build)
        return asyncio.run(_write_through(threaded, None, directories.root, "start"))


class _Closing(Connection, Protocol):
    """A connection to a control plane, closed once done with."""

    async def close(self) -> None: ...


async def _write_through(
    connection: _Closing, link: Link | None, root: Path, start: RunStart
) -> Outcome:
    """How writing the overview of the workspace at ``root`` through ``connection``, told how its
    ``link`` to a control plane in another process stands, if it has one, starting the run its
    task waits in as ``start`` says, ended, its lines printed; Ctrl+C interrupts it, and the
    connection is closed after."""
    interrupted = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, interrupted.set)
    run = OverviewRun(str(root), start, CLIENT, typer.echo, interrupted, link)
    try:
        return await write_overview(connection, run)
    finally:
        loop.remove_signal_handler(signal.SIGINT)
        await connection.close()
