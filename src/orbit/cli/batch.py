"""The ``orbit batch`` commands: writing a batch file's template, checking a batch file and its
repository list on this machine, starting, stopping, resuming and deleting a batch on the running
orbit serve, and saying how its batches stand, following one until it finishes if asked."""

import asyncio
import os
from collections.abc import Awaitable, Mapping
from pathlib import Path
from typing import Annotated, NoReturn, Protocol

import typer

from orbit import __version__
from orbit.agent import (
    PathFacts,
    check_batch,
    drop_repeats,
    list_named_paths,
    make_path_absolute,
    make_paths_absolute,
    read_path_facts,
    resolve_config_dir,
    resolve_state_dir,
)
from orbit.cli.errors import _exit_on
from orbit.cli.joining import joined_client, joining_for
from orbit.cli.options import ConfigDirOption, StateDirOption
from orbit.cli.overview import _find_running_orbit
from orbit.headless.batch_progress import DETACHED, Failed, Finished, word_accepted
from orbit.headless.batch_run import (
    change_batch,
    read_and_follow,
    read_batches,
    start_and_follow,
    start_batch,
)
from orbit.headless.batch_status import (
    find_batch,
    word_batch_detail,
    word_batches,
    word_deleted,
    word_resumed,
    word_stopped,
    word_unknown_batch,
)
from orbit.headless.overview_run import Connection
from orbit.protocol import BatchStopMode, DeleteBatch, Link, ResumeBatch, StopBatch
from orbit.protocol.batches import (
    BatchFileError,
    BatchProblem,
    BatchSpec,
    parse_batch_file,
    read_repos_path,
)

REPOS_FILE = "repos.txt"
BATCH_TEMPLATE = """\
# A batch: one staged goal run in every repository of a list. Check it with orbit batch check.
name = "bug-sweep"
# The repository list: one path or URL per line, relative to this file.
repos = "repos.txt"
# How many repositories run at once (default 4, at least 1).
parallel = 4
# A repository that stages hand their results to (optional; a stage's handoff needs it).
hub = "/home/me/code/findings"

# The stages, in order: each repository's planner is given each stage's goal in turn, once the
# one before it is done.
[[stages]]
title = "Analyse"
goal = "Survey the repository: its languages, build, tests, and risky areas."
# When the stage's goal is met; every stage needs one.
done = "A docs bundle describes the code and how it's checked."
# A task for the hub when the stage is done (optional): {repo}, {path} and {summary} are filled.
handoff = "Add {repo} to the shared bundle from this summary: {summary}"
"""
REPOS_TEMPLATE = """\
# One repository per line: a path, relative to this file, or a URL to clone.
# Blank lines and lines starting with # are ignored.
# ../my-project
# https://github.com/me/other-project.git
"""
BATCH_EXISTS = "{path} exists; give another file, or edit that one."
NEEDS_SERVE = "orbit batch needs a running orbit serve; start one with orbit serve."
FOLLOW_NEEDS_NAME = "Name the batch to follow: orbit batch status NAME --follow."
CLIENT = f"orbit-batch {__version__}"
"""What ``orbit batch`` greets a control plane as."""

BatchFileArgument = Annotated[
    Path,
    typer.Argument(metavar="FILE", help="The batch file, such as batch.toml.", show_default=False),
]


def init(file: BatchFileArgument) -> None:
    """Write a commented batch file template to FILE, and, if it's missing, a repos.txt beside
    it holding only commented example lines.

    An existing batch file is left as it is, exiting with status 1.
    """
    if file.exists():
        typer.echo(BATCH_EXISTS.format(path=file), err=True)
        raise typer.Exit(1)
    repos = file.parent / REPOS_FILE
    with _exit_on(OSError):
        file.write_text(BATCH_TEMPLATE)
        if not repos.exists():
            repos.write_text(REPOS_TEMPLATE)
    typer.echo(f"Wrote {file}; list its repositories in {repos}, then run orbit batch check.")


BatchNameArgument = Annotated[
    str | None,
    typer.Argument(metavar="NAME", help="The batch to say each repository of.", show_default=False),
]


BatchToChangeArgument = Annotated[
    str, typer.Argument(metavar="NAME", help="The batch's name.", show_default=False)
]

NowOption = Annotated[
    bool,
    typer.Option("--now", help="Cancel the running phases' work too, rather than let it finish."),
]


FollowOption = Annotated[
    bool,
    typer.Option(
        "--follow",
        help="Stay, printing a line for each repository that changes, until the batch finishes.",
    ),
]


class _Joined(Connection, Link, Protocol):
    """A connection to a control plane in another process, closed once done with."""

    async def close(self) -> None: ...


def check(file: BatchFileArgument) -> None:
    """Check the batch file FILE and its repository list on this machine, without contacting a
    server, printing each problem on its own line.

    Exits with status 0 if there are no errors (warnings are allowed), 1 if there are, or the
    repository list can't be read, and 2 if the batch file can't be read or isn't TOML.
    """
    spec, _ = _read_checked_spec(file)
    typer.echo(f"Batch {spec.name}: {len(spec.repos)} repositories, {len(spec.stages)} stages.")


def start(
    ctx: typer.Context,
    file: BatchFileArgument,
    follow: FollowOption = False,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Start the batch the batch file FILE describes on the orbit serve running here, sending
    its repository list's entries, checked first on this machine as orbit batch check does,
    without those the check warns repeat one before them, and return once it's accepted; a
    batch of its name kept already is updated, saying how many repositories were added,
    dropped, and kept though removed as they had started; with --follow, stay, printing a line
    for each repository that changes, until it finishes.

    Exits with status 0 once the batch is accepted, or with --follow once it finishes, 1 if the
    check finds errors, no orbit serve is running, it refuses the batch or, following, the
    connection is lost, 2 if the batch file can't be read or isn't TOML, and 130 when Ctrl+C
    stops it following, the batch carrying on.
    """
    spec = drop_repeats(*_read_checked_spec(file))
    client = _join(ctx, state, config_dir)
    if follow:
        _follow(client, start_and_follow(client, client, CLIENT, spec, typer.echo))
    outcome = asyncio.run(_close_after(client, start_batch(client, client, CLIENT, spec)))
    if isinstance(outcome, Failed):
        _fail(outcome.message)
    typer.echo(word_accepted(spec, outcome))


def status(
    ctx: typer.Context,
    name: BatchNameArgument = None,
    follow: FollowOption = False,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Say how the batches the orbit serve running here keeps stand, a line each; with NAME,
    that batch's line, then a line for each of its repositories, and with --follow, stay,
    printing a line for each repository that changes, until it finishes.

    Exits with status 0 once said, or with --follow once the batch finishes, 1 if no orbit serve
    is running, it can't be asked, it keeps no batch named NAME or, following, the connection is
    lost, 2 for --follow without NAME, and 130 when Ctrl+C stops it following, the batch carrying
    on.
    """
    if follow:
        _follow_status(ctx, name, state, config_dir)
    client = _join(ctx, state, config_dir)
    batches = asyncio.run(_close_after(client, read_batches(client, client, CLIENT)))
    if isinstance(batches, Failed):
        _fail(batches.message)
    if name is None:
        lines = word_batches(batches)
    else:
        batch = find_batch(batches, name)
        if batch is None:
            _fail(word_unknown_batch(name))
        lines = word_batch_detail(batch)
    for line in lines:
        typer.echo(line)


def stop(
    ctx: typer.Context,
    name: BatchToChangeArgument,
    now: NowOption = False,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Stop the batch NAME on the orbit serve running here: no repository starts and no stage
    is sent, and its running phases finish without waking their planners again; with --now,
    their work is cancelled too. A stopped batch carries on with orbit batch resume.

    Exits with status 0 once it's stopped, and 1 if no orbit serve is running or it refuses, as
    when it keeps no batch named NAME.
    """
    mode: BatchStopMode = "now" if now else "finish"
    _change(ctx, state, config_dir, StopBatch(name=name, mode=mode))
    typer.echo(word_stopped(name, mode))


def resume(
    ctx: typer.Context,
    name: BatchToChangeArgument,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Resume the batch NAME on the orbit serve running here: its failed repositories are tried
    again, its running ones' planners carry on, and its line fills up to parallel again.

    Exits with status 0 once it's resumed, and 1 if no orbit serve is running or it refuses, as
    when it keeps no batch named NAME.
    """
    _change(ctx, state, config_dir, ResumeBatch(name=name))
    typer.echo(word_resumed(name))


def delete(
    ctx: typer.Context,
    name: BatchToChangeArgument,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Delete the stopped or finished batch NAME on the orbit serve running here, keeping its
    sessions; the workspaces it added stop being served, but for those busy or viewed.

    Exits with status 0 once it's deleted, and 1 if no orbit serve is running or it refuses, as
    when the batch is running or it keeps no batch named NAME.
    """
    _change(ctx, state, config_dir, DeleteBatch(name=name))
    typer.echo(word_deleted(name))


def _change(
    ctx: typer.Context,
    state: Path | None,
    config_dir: Path | None,
    command: StopBatch | ResumeBatch | DeleteBatch,
) -> None:
    """Send ``command`` to the orbit serve running on the ``state`` directory, joined as
    :func:`_join` says; exits with status 1, saying why, if it's refused or can't be sent."""
    client = _join(ctx, state, config_dir)
    outcome = asyncio.run(_close_after(client, change_batch(client, client, CLIENT, command)))
    if isinstance(outcome, Failed):
        _fail(outcome.message)


def _read_checked_spec(file: Path) -> tuple[BatchSpec, Mapping[str, PathFacts]]:
    """The batch the batch file ``file`` describes, checked with its repository list on this
    machine, each problem printed on its own line, and the facts of the paths it names. Exits as
    :func:`check` says if it can't be read or has errors."""
    with _exit_on(
        OSError,
        UnicodeDecodeError,
        message=lambda exc: f"Can't read the batch file {file}: {exc}",
    ):
        text = file.read_text()
    spec = _read_spec(file, text)
    facts = {path: read_path_facts(path) for path in list_named_paths(spec)}
    problems = check_batch(spec, facts)
    _say(problems)
    if any(problem.severity == "error" for problem in problems):
        raise typer.Exit(1)
    return spec, facts


def _join(ctx: typer.Context, state: Path | None, config_dir: Path | None) -> _Joined:
    """The connection to the orbit serve running on the ``state`` directory, joined with the
    flags in ``ctx`` and what the config directory ``config_dir`` holds.

    Exits with status 1 if none is running, and 2 if it can't be joined, as
    :func:`_find_running_orbit` and :func:`joined_client` say.
    """
    user_config = resolve_config_dir(config_dir, os.environ)
    found = _find_running_orbit(resolve_state_dir(state, os.environ), user_config)
    if found is None:
        _fail(NEEDS_SERVE)
    return joined_client(found.url, joining_for(ctx, found.files, user_config, None))


def _follow_status(
    ctx: typer.Context, name: str | None, state: Path | None, config_dir: Path | None
) -> NoReturn:
    """Say the batch ``name`` and follow it, as :func:`status` does with --follow, on the orbit
    serve running on the ``state`` directory, joined as :func:`_join` says; exits with status 2
    without ``name``."""
    if name is None:
        typer.echo(FOLLOW_NEEDS_NAME, err=True)
        raise typer.Exit(2)
    client = _join(ctx, state, config_dir)
    _follow(client, read_and_follow(client, client, CLIENT, name, typer.echo))


def _follow(client: _Joined, following: Awaitable[Finished | Failed]) -> NoReturn:
    """Follow a batch with ``following``, closing ``client`` after, and exit: with status 0 once
    it finishes, 1, saying why, if it can't be followed, and 130, saying the batch carries on,
    when Ctrl+C stops it."""
    try:
        outcome = asyncio.run(_close_after(client, following))
    except KeyboardInterrupt:
        typer.echo(DETACHED)
        raise typer.Exit(130) from None
    if isinstance(outcome, Failed):
        _fail(outcome.message)
    raise typer.Exit(0)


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


def _read_spec(file: Path, text: str) -> BatchSpec:
    """The batch the batch file ``file``, holding ``text``, describes, with its paths made
    absolute. Exits as :func:`check` says if it's refused."""
    repos_path = read_repos_path(text)
    if isinstance(repos_path, BatchFileError):
        _refuse(repos_path)
    list_file = make_path_absolute(repos_path, file.parent)
    try:
        repos_text = list_file.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        unreadable = f"Can't read the repository list {list_file}: {exc}"
        _refuse(BatchFileError(kind="invalid", problems=(_make_error(unreadable),)))
    spec = parse_batch_file(text, repos_text)
    if isinstance(spec, BatchFileError):
        _refuse(spec)
    return make_paths_absolute(spec, file.parent, list_file.parent)


def _refuse(error: BatchFileError) -> NoReturn:
    """Say ``error``'s problems, and exit with status 2 if the batch file isn't TOML, else 1."""
    _say(error.problems)
    raise typer.Exit(2 if error.kind == "not_toml" else 1)


def _say(problems: tuple[BatchProblem, ...]) -> None:
    """Print each of ``problems`` on its own line, its severity first."""
    for problem in problems:
        typer.echo(f"{problem.severity}: {problem.message}")


def _make_error(message: str) -> BatchProblem:
    """An error about the batch as a whole saying ``message``."""
    return BatchProblem(severity="error", message=message)
