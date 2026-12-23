import asyncio
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

from orbit.execution.cancelling import waited_out

TOMBSTONE_SUFFIX = ".purging"


def make_building_dir(target: Path) -> Path:
    """A new, empty directory beside ``target`` to build it in, unlike any other from this
    process or another. Raises ``OSError`` when it, or the directory it goes in, can't be made."""
    target.parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))


class BuildingDirFailed(Exception):
    def __init__(self, error: OSError) -> None:
        super().__init__(str(error))
        self.error = error


async def build_in_place(target: Path, build: Callable[[Path], Awaitable[None]]) -> None:
    """Make ``target`` by awaiting ``build`` on a new building directory beside it, then renaming
    that into place; one that fails or is cancelled partway leaves nothing at ``target`` and
    nothing beside it. Raises ``BuildingDirFailed`` when the building directory can't be made,
    ``OSError`` when the rename fails, and whatever ``build`` raises."""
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
    return directory.with_name(f".{directory.name}{TOMBSTONE_SUFFIX}")


def remove_moved_aside(directory: Path) -> None:
    """Delete ``directory``, and what an earlier attempt left of it, moving it aside first, so a
    deletion that stops partway leaves nothing at its path and the next attempt finishes it.
    Raises ``OSError`` when it can't."""
    tombstone = find_tombstone(directory)
    if directory.exists():
        _remove_tree(tombstone)
        directory.rename(tombstone)
    _remove_tree(tombstone)


def _remove_tree(directory: Path) -> None:
    if directory.exists():
        shutil.rmtree(directory)
