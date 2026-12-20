"""Stating a file at its real path, and every directory up that path, as a reader checking that
the file keeps others out sees them."""

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from orbit.protocol.privacy import PathEntry


class PathUnreadable(Exception):
    """A file, or a directory up its real path, can't be stated; ``reason`` says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RealPath:
    """A file at its real path, stated with every directory up it.

    ``path`` is the file's real path; ``entries`` each directory of it from ``/`` down and then
    the file; ``size`` the file's size in bytes.
    """

    path: str
    entries: tuple[PathEntry, ...]
    size: int

    @property
    def file(self) -> PathEntry:
        """The file's own entry, the last of :attr:`entries`."""
        return self.entries[-1]


def read_real_path(given: Path) -> RealPath | None:
    """The file at ``given``'s real path, symlinks resolved, with every directory up it; none
    when there's no file there.

    Raises :class:`PathUnreadable` if it, or a directory up its path, can't be stated for any
    other reason.
    """
    resolved = os.path.realpath(given)
    try:
        status = os.stat(resolved)
        entries = _read_entries(resolved)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise PathUnreadable(error.strerror or str(error)) from None
    return RealPath(resolved, entries, status.st_size)


def _read_entries(resolved: str) -> tuple[PathEntry, ...]:
    """The mode and owner of each directory of the real path ``resolved``, from ``/`` down, and
    then of the file itself."""
    steps = (*reversed(PurePosixPath(resolved).parents), PurePosixPath(resolved))
    return tuple(_read_entry(str(step)) for step in steps)


def _read_entry(path: str) -> PathEntry:
    """The mode and owner of ``path``."""
    status = os.stat(path)
    return PathEntry(path, status.st_mode, status.st_uid)
