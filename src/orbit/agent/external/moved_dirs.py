"""Directories made under a hidden name beside where they go and renamed into place, and deleted
by moving them aside first, so neither leaves anything half done at their path.

Both names start with a dot, which the checkouts, mirrors, clones and lock directories these
build and delete never do, so neither collides with one. A tombstone is ``.<name>.purging``;
the shared checkouts used ``.<name>.dropping`` before, and what an attempt then left stays,
hidden, until purging deletes the workspace's checkouts with it.
"""

import asyncio
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

from orbit.execution.cancelling import waited_out

TOMBSTONE_SUFFIX = ".purging"
"""What a directory's tombstone's name adds to its own, after a leading dot."""


def make_building_dir(target: Path) -> Path:
    """A new, empty directory beside ``target`` to build it in, named for it with a leading
    dot and unlike any other, from this process or another.

    Raises ``OSError`` when it, or the directory it goes in, can't be made.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))


class BuildingDirFailed(Exception):
    """The building directory for a directory couldn't be made, for the ``OSError`` ``error``,
    whose words it carries."""

    def __init__(self, error: OSError) -> None:
        super().__init__(str(error))
        self.error = error


async def build_in_place(target: Path, build: Callable[[Path], Awaitable[None]]) -> None:
    """Make ``target`` by awaiting ``build`` on a new building directory beside it, as
    ``make_building_dir`` makes it, then renaming that into place; the building directory is
    deleted off the event loop on every path, cancellation included, so a make that fails or is
    cancelled partway leaves nothing at ``target`` and nothing beside it.

    Raises ``BuildingDirFailed`` when the building directory can't be made, ``OSError`` when
    the rename fails, and whatever ``build`` raises, unchanged.
    """
    try:
        building = make_building_dir(target)
    except OSError as error:
        raise BuildingDirFailed(error) from error
    try:
        await build(building)
        building.rename(target)
    finally:
        await waited_out(asyncio.to_thread(shutil.rmtree, building, ignore_errors=True))


def find_tombstone(directory: Path) -> Path:
    """Where ``directory`` is moved to be deleted: beside it, named for it with a leading
    dot."""
    return directory.with_name(f".{directory.name}{TOMBSTONE_SUFFIX}")


def remove_moved_aside(directory: Path) -> None:
    """Delete ``directory`` and all it holds, if it's there, and what an earlier attempt left
    of it. It's moved aside first, so a deletion that stops partway leaves nothing at its path
    for the next attempt to find half deleted, and the next attempt finishes it.

    Raises ``OSError`` when it can't.
    """
    tombstone = find_tombstone(directory)
    if directory.exists():
        _remove_tree(tombstone)
        directory.rename(tombstone)
    _remove_tree(tombstone)


def _remove_tree(directory: Path) -> None:
    """Delete ``directory`` and all it holds, if it's there; raises ``OSError`` if it can't."""
    if directory.exists():
        shutil.rmtree(directory)
