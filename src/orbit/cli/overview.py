"""orbit overview: the project's overview written by the orbit running here, or by one run here
for it."""

import asyncio
import logging
import os
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Protocol

import typer

from orbit import __version__
from orbit.agent import list_tracked_files, resolve_config_dir, resolve_state_dir
from orbit.cli.backend import Backend, Directories, open_backend, resolve_workspace, run_in_process
from orbit.cli.errors import exit_on, read_configured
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
from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_policy import choose_bundling, refuse_handing, refuse_options
from orbit.headless.overview_progress import (
    OVERVIEW_SESSION,
    Committing,
    ExitCode,
    Outcome,
    RunStart,
    exit_code,
)
from orbit.headless.overview_run import Connection, OverviewRun, write_overview
from orbit.protocol import BUNDLE_INDEX, CommandEnvelope, EventEnvelope, Link, has_bundle

CLIENT = f"orbit-overview {__version__}"
"""What ``orbit overview`` greets a control plane as."""

NoCommitOption = Annotated[
    bool,
    typer.Option(
        "--no-commit",
        help="Write the overview into the working tree, uncommitted, with orbit run here (refused"
        " while an orbit serve is running here).",
    ),
]

NoBundleOption = Annotated[
    bool,
    typer.Option(
        "--no-bundle",
        help="Without a docs bundle (docs/index.md), write the overview from the code, rather than"
        " bootstrapping a bundle first.",
    ),
]

ConvertDocsOption = Annotated[
    bool,
    typer.Option(
        "--convert-docs",
        help="Bootstrapping the docs bundle, convert the existing docs into it, rather than"
        " building it beside them.",
    ),
]


@dataclass(frozen=True)
class _Asked:
    """What ``orbit overview`` was asked to do with the writer's work, ``committing``, and with
    a missing docs bundle, ``bundling``."""

    committing: Committing
    bundling: Bundling


def update(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    ctx: typer.Context,
    workspace: WorkspaceOption = Path("."),
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
    no_commit: NoCommitOption = False,
    no_bundle: NoBundleOption = False,
    convert_docs: ConvertDocsOption = False,
) -> None:
    """Write or update the project's overview, docs/overview.html, and wait until it's done.

    When an orbit serve is running here, it hands the overview trigger to that orbit, in its
    open session; otherwise it runs orbit here, in a new session named overview, kept like any.
    With ``no_commit`` it runs orbit here without a worktree, so the page is written into the
    working tree uncommitted, and refuses to hand it to an orbit serve running here.
    Without a docs bundle, run here, it first bootstraps one: the planner plans it in one turn at
    the autonomous depth, beside the existing docs or, with ``convert_docs``, converting them, and
    its tasks run; with ``no_bundle`` it doesn't, and the writer works from the code. It refuses
    to hand the overview of a project without a bundle to an orbit serve running here, unless
    ``no_bundle``. It prints each step of the bootstrap and of the overview writer's task, then
    where the page landed, or why it didn't. Exits with status 0 once the overview landed, or was
    written in place outside git or with ``no_commit``, 1 if it or the bootstrap failed, couldn't
    land or couldn't be handed over, 130 when interrupted with Ctrl+C, which stops the writer,
    its work kept, and 2 when ``convert_docs`` is given with ``no_bundle``.
    """
    usage_error = refuse_options(no_bundle, convert_docs)
    if usage_error is not None:
        typer.echo(usage_error, err=True)
        raise typer.Exit(2)
    user_config = resolve_config_dir(config_dir, os.environ)
    state_dir = resolve_state_dir(state, os.environ)
    root = resolve_workspace(workspace)
    committing: Committing = "no_commit" if no_commit else "commit"
    bundled = _is_bundled(root)
    asked = _Asked(committing, choose_bundling(bundled, no_bundle, convert_docs))
    found = find_running_orbit(state_dir, user_config)
    if found is None:
        outcome = _run_here(Directories(root, state_dir, user_config), asked)
    else:
        outcome = _write_handed_off(ctx, found, user_config, root, asked)
    raise typer.Exit(exit_code(outcome))


def _is_bundled(root: Path) -> bool:
    """Whether the workspace at ``root`` has a docs bundle, as :func:`has_bundle` says of the
    files git tracks there, or, outside git, whether its index is on disk."""
    tracked = list_tracked_files(str(root))
    if tracked is None:
        return (root / BUNDLE_INDEX).is_file()
    return has_bundle(tracked)


def _write_handed_off(
    ctx: typer.Context, found: Discovered, config_dir: Path, root: Path, asked: _Asked
) -> Outcome:
    """How writing the overview of the workspace at ``root``, handed to the orbit ``found``
    running here, joined with what the config directory ``config_dir`` holds, ended.

    Exits with status 1, sending nothing, if ``asked`` wants the work uncommitted, or the docs
    bundle bootstrapped first.
    """
    refusal = refuse_handing(asked.committing, asked.bundling)
    if refusal is not None:
        typer.echo(refusal, err=True)
        raise typer.Exit(ExitCode.FAILED)
    client = joined_client(found.url, joining_for(ctx, found.files, config_dir, None))
    return asyncio.run(_write_through(client, client, root, "leave", asked))


def find_running_orbit(state: Path, config_dir: Path) -> Discovered | None:
    """The orbit serve running on the ``state`` directory, as :func:`discover_control_plane` finds
    it, shown what the config directory ``config_dir`` holds; none if there's none.

    Exits with status 2 if the token, the user config, the CA or the client certificate can't be
    used, the control plane turns the token away, or refuses the handshake.
    """
    given = ClientFiles()
    refused = messages.LOCAL_TOKEN_REFUSED_JOIN_ONLY.format(path=given.token_path(config_dir))
    with (
        exit_on(TokenRejected, message=lambda _: refused),
        exit_on(HandshakeRefused, *LOCAL_ERRORS),
    ):
        return read_configured(lambda: discover_control_plane(state, given, config_dir))


def _run_here(directories: Directories, asked: _Asked) -> Outcome:
    """How writing the overview with orbit run here, over the workspace in ``directories``, in a
    new session named overview, ended, the docs bundle bootstrapped first as ``asked`` says, and
    its work, the bundle's included, kept as it says: without a worktree, so in the working tree
    uncommitted, for ``no_commit``.

    Exits with status 2 if the workspace can't be opened.
    """
    # Only warnings, as orbit serve logs, between the lines the run prints.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # No reviews: they'd start as the work lands, and be cut short as the command exits.
    flags = Backend(
        model=None,
        tools=None,
        web=None,
        worktree=asked.committing == "commit",
        review=False,
        usage=True,
        new=True,
        name=OVERVIEW_SESSION,
    )
    with run_in_process(flags, directories, pick_session=False, make=open_backend) as backend:
        threaded = ThreadedSession[CommandEnvelope, EventEnvelope](backend.build)
        written = _write_through(threaded, None, directories.root, "start", asked)
        return asyncio.run(written)


class _Closing(Connection, Protocol):
    """A connection to a control plane, closed once done with."""

    async def close(self) -> None: ...


async def _write_through(
    connection: _Closing, link: Link | None, root: Path, start: RunStart, asked: _Asked
) -> Outcome:
    """How writing the overview of the workspace at ``root`` through ``connection``, told how its
    ``link`` to a control plane in another process stands, if it has one, starting the run its
    task waits in as ``start`` says and doing as ``asked`` with its work and the docs bundle,
    ended, its lines printed; Ctrl+C interrupts it, and the connection is closed after."""
    interrupted = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, interrupted.set)
    run = OverviewRun(
        str(root), start, CLIENT, typer.echo, interrupted, link, asked.committing, asked.bundling
    )
    try:
        return await write_overview(connection, run)
    finally:
        loop.remove_signal_handler(signal.SIGINT)
        await connection.close()
