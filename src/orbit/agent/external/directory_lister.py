import asyncio
import os
from pathlib import Path

from orbit.agent.domain.listings import FoundDirectory


class DirectoryLister:
    async def resolved(self, path: str) -> str:
        return await asyncio.to_thread(lambda: str(Path(path).resolve()))

    async def directories(self, path: str) -> list[FoundDirectory]:
        """The directories in the directory at ``path``. Raises :class:`OSError`, such as
        :class:`FileNotFoundError` or :class:`PermissionError`, when it can't be read."""
        return await asyncio.to_thread(_directories, path)


def _directories(path: str) -> list[FoundDirectory]:
    with os.scandir(path) as entries:
        return [directory for entry in entries if (directory := _found(entry)) is not None]


def _found(entry: os.DirEntry[str]) -> FoundDirectory | None:
    try:
        if not entry.is_dir():
            return None
        target = os.readlink(entry.path) if entry.is_symlink() else None
    except OSError:
        return None
    return FoundDirectory(
        name=entry.name,
        path=os.path.realpath(entry.path),
        is_repository=os.path.lexists(os.path.join(entry.path, ".git")),
        target=target,
    )
