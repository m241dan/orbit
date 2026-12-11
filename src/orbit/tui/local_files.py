"""The files on the TUI's own machine that the prompt's ``@`` tokens attach, looked at off the
event loop, paths relative to the working directory and ``~`` expanded."""

import asyncio
import base64
import stat
from collections.abc import Sequence
from pathlib import Path

from orbit.tui.view.attaching import FileUnreadable


class DiskFiles:
    """The files on this machine's disk, as :class:`orbit.tui.view.attaching.LocalFiles`."""

    async def find_sizes(self, paths: Sequence[str]) -> dict[str, int | None]:
        return await asyncio.to_thread(find_sizes, paths)

    async def read_encoded(self, path: str) -> str:
        return await asyncio.to_thread(read_encoded, path)

    async def list_names(self, folder: str) -> tuple[str, ...]:
        return await asyncio.to_thread(list_names, folder)


def find_sizes(paths: Sequence[str]) -> dict[str, int | None]:
    """The size in bytes of the file each of ``paths`` names, or none for one naming no file."""
    return {path: find_size(path) for path in paths}


def find_size(path: str) -> int | None:
    """The size in bytes of the file at ``path``, or none when it names no regular file."""
    try:
        status = Path(path).expanduser().stat()
    except OSError:
        return None
    return status.st_size if stat.S_ISREG(status.st_mode) else None


def read_file(path: str) -> bytes:
    """The content of the file at ``path``; raises :class:`FileUnreadable` naming it and why."""
    try:
        return Path(path).expanduser().read_bytes()
    except OSError as exc:
        raise FileUnreadable(f"{path}: {exc.strerror or exc}") from exc


def read_encoded(path: str) -> str:
    """The content of the file at ``path`` in base64; raises :class:`FileUnreadable` naming it
    and why."""
    return base64.b64encode(read_file(path)).decode("ascii")


def list_names(folder: str) -> tuple[str, ...]:
    """The names of the entries in ``folder``, the working directory when it's empty, folders
    with a trailing ``/``; none when it can't be listed."""
    try:
        entries = tuple(Path(folder or ".").expanduser().iterdir())
    except OSError:
        return ()
    return tuple(f"{entry.name}/" if entry.is_dir() else entry.name for entry in entries)
