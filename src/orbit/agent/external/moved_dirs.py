"""Directories made under a hidden name beside where they go and renamed into place, and deleted
by moving them aside first, so neither leaves anything half done at their path.

Both names start with a dot, which the checkouts, mirrors, clones and lock directories these
build and delete never do, so neither collides with one. A tombstone is ``.<name>.purging``;
the shared checkouts used ``.<name>.dropping`` before, and what an attempt then left stays,
hidden, until purging deletes the workspace's checkouts with it.
"""

import shutil
import tempfile
from pathlib import Path

TOMBSTONE_SUFFIX = ".purging"
"""What a directory's tombstone's name adds to its own, after a leading dot."""


def make_building_dir(target: Path) -> Path:
    """A new, empty directory beside ``target`` to build it in, named for it with a leading
    dot and unlike any other, from this process or another.

    Raises ``OSError`` when it, or the directory it goes in, can't be made.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))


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
