import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Annotated

import typer

from orbit import __version__
from orbit.agent.api import list_tracked_files, resolve_config_dir, resolve_state_dir
from orbit.cli.backend import Backend, Directories, open_backend, resolve_workspace, run_in_process
from orbit.cli.errors import fail, refuse
from orbit.cli.finding import FoundControlPlane, find_local_control_plane
from orbit.cli.joined import Closing, close_after, join_found
from orbit.cli.options import ConfigDirOption, StateDirOption, WorkspaceOption
from orbit.execution.threads import ThreadedSession
from orbit.headless.bundle_progress import Bundling
from orbit.headless.exchange import Channel, Greeting
from orbit.headless.overview_policy import choose_bundling, refuse_handing, refuse_options
from orbit.headless.overview_progress import (
    CLOSED,
    HELLO_ID,
    OVERVIEW_SESSION,
    Outcome,
    RunStart,
    exit_code,
)
from orbit.headless.overview_run import OverviewRun, write_overview
from orbit.protocol import BUNDLE_INDEX, CommandEnvelope, EventEnvelope, Link, has_bundle

CLIENT = f"orbit-overview {__version__}"
GREETING = Greeting(CLIENT, HELLO_ID, CLOSED)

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


def update(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    workspace: WorkspaceOption = Path("."),
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
    no_bundle: NoBundleOption = False,
    convert_docs: ConvertDocsOption = False,
) -> None:
    """Write or update the project's overview, docs/overview.html, and wait until it's done.

    When an orbit serve is running here, it hands the overview trigger to that orbit, in its open
    session; otherwise it runs orbit here, in a new session named overview, kept like any. Without a
    docs bundle, run here, it first bootstraps one: the planner plans it in one turn at the
    autonomous depth, beside the existing docs or, with ``convert_docs``, converting them, and its
    tasks run; with ``no_bundle`` it doesn't, and the writer works from the code. It refuses to hand
    the overview of a project without a bundle to an orbit serve running here, unless ``no_bundle``.
    It prints each step of the bootstrap and of the overview writer's task, then where the page
    landed, or why it didn't. Exits with status 0 once the overview landed, or its task completed
    with nothing to merge, 1 if it or the bootstrap failed, couldn't land or couldn't be handed
    over, or no runner answers as it runs orbit here, 130 when interrupted with Ctrl+C, which stops
    the writer, its work kept, and 2 when ``convert_docs`` is given with ``no_bundle``.
    """
    usage_error = refuse_options(no_bundle, convert_docs)
    if usage_error is not None:
        refuse(usage_error)
    user_config = resolve_config_dir(config_dir, os.environ)
    state_dir = resolve_state_dir(state, os.environ)
    root = resolve_workspace(workspace)
    bundling = choose_bundling(_is_bundled(root), no_bundle, convert_docs)
    found = find_local_control_plane(state_dir, user_config)
    if found is None:
        outcome = _run_here(Directories(root, state_dir, user_config), bundling)
    else:
        outcome = _write_handed_off(found, user_config, root, bundling)
    raise typer.Exit(exit_code(outcome))


def _is_bundled(root: Path) -> bool:
    tracked = list_tracked_files(str(root))
    if tracked is None:
        return (root / BUNDLE_INDEX).is_file()
    return has_bundle(tracked)


def _write_handed_off(
    found: FoundControlPlane, config_dir: Path, root: Path, bundling: Bundling
) -> Outcome:
    refusal = refuse_handing(bundling)
    if refusal is not None:
        fail(refusal)
    client = join_found(found, config_dir)
    return asyncio.run(_write_through(client, client, root, "leave", bundling))


def _run_here(directories: Directories, bundling: Bundling) -> Outcome:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    flags = Backend(
        model=None,
        tools=None,
        web=None,
        review=False,
        usage=True,
        new=True,
        name=OVERVIEW_SESSION,
    )
    with run_in_process(flags, directories, pick_session=False, make=open_backend) as backend:
        threaded = ThreadedSession[CommandEnvelope, EventEnvelope](backend.build)
        written = _write_through(threaded, None, directories.root, "start", bundling)
        return asyncio.run(written)


async def _write_through(
    connection: Closing, link: Link | None, root: Path, start: RunStart, bundling: Bundling
) -> Outcome:
    interrupted = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, interrupted.set)
    run = OverviewRun(str(root), start, typer.echo, interrupted, bundling)
    try:
        return await close_after(
            connection, write_overview(Channel(connection, link, GREETING), run)
        )
    finally:
        loop.remove_signal_handler(signal.SIGINT)
