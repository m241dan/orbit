"""The copies an earlier orbit left for agents whose role works in a copy, outside git: copies
of the workspace's directory, in orbit's state directory, a folder for each workspace, listed and
removed here."""

import asyncio
import shutil
from pathlib import Path

from orbit.agent.application.ports import TreeFailed

COPIES_DIR = "copies"
"""The folder in the state directory the copies were made in, a folder for each workspace."""

PREFIX = "copy-"
"""What the names of the copies start with."""


def copies_folder(state_dir: Path, workspace_id: str) -> Path:
    """The folder the copies of the workspace ``workspace_id`` were made in, in ``state_dir``."""
    return state_dir / COPIES_DIR / workspace_id


def _copies_in(folder: Path) -> set[Path]:
    """The copies in ``folder``; none when it's missing.

    Raises ``TreeFailed`` when it can't be listed.
    """
    try:
        if not folder.is_dir():
            return set()
        return {path for path in folder.iterdir() if path.is_dir() and path.name.startswith(PREFIX)}
    except OSError as error:
        raise TreeFailed(f"Couldn't list the copies in {folder}: {error}") from error


class DirectoryCopies:
    """The copies of a workspace's directory left in ``folder``."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    async def remove(self, path: str) -> None:
        await asyncio.to_thread(shutil.rmtree, path, ignore_errors=True)

    async def leftovers(self) -> list[str]:
        found = await asyncio.to_thread(_copies_in, self._folder)
        return sorted(str(path) for path in found)
