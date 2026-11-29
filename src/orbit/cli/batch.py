"""The ``orbit batch`` commands: writing a batch file's template, and checking a batch file and
its repository list on this machine."""

from pathlib import Path
from typing import Annotated, NoReturn

import typer

from orbit.agent import check_batch, list_named_paths, make_paths_absolute, read_path_facts
from orbit.cli.errors import _exit_on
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


def check(file: BatchFileArgument) -> None:
    """Check the batch file FILE and its repository list on this machine, without contacting a
    server, printing each problem on its own line.

    Exits with status 0 if there are no errors (warnings are allowed), 1 if there are, or the
    repository list can't be read, and 2 if the batch file can't be read or isn't TOML.
    """
    with _exit_on(OSError, message=lambda exc: f"Can't read the batch file {file}: {exc}"):
        text = file.read_text()
    spec = _read_spec(file, text)
    facts = {path: read_path_facts(path) for path in list_named_paths(spec)}
    problems = check_batch(spec, facts)
    _say(problems)
    if any(problem.severity == "error" for problem in problems):
        raise typer.Exit(1)
    typer.echo(f"Batch {spec.name}: {len(spec.repos)} repositories, {len(spec.stages)} stages.")


def _read_spec(file: Path, text: str) -> BatchSpec:
    """The batch the batch file ``file``, holding ``text``, describes, with its paths made
    absolute. Exits as :func:`check` says if it's refused."""
    repos_path = read_repos_path(text)
    if isinstance(repos_path, BatchFileError):
        _refuse(repos_path)
    list_file = file.parent / Path(repos_path).expanduser()
    try:
        repos_text = list_file.read_text()
    except OSError as exc:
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
