import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from orbit.protocol.privacy import PathEntry
from orbit.wording import word_os_error


class PathUnreadable(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RealPath:
    path: str
    entries: tuple[PathEntry, ...]
    size: int

    @property
    def file(self) -> PathEntry:
        return self.entries[-1]


def read_real_path(given: Path) -> RealPath | None:
    """Raises :class:`PathUnreadable` when the file, or a directory up its real path, can't be
    stated for a reason other than there being no file."""
    resolved = os.path.realpath(given)
    try:
        status = os.stat(resolved)
        entries = _read_entries(resolved)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise PathUnreadable(word_os_error(error)) from None
    return RealPath(resolved, entries, status.st_size)


def _read_entries(resolved: str) -> tuple[PathEntry, ...]:
    steps = (*reversed(PurePosixPath(resolved).parents), PurePosixPath(resolved))
    return tuple(_read_entry(str(step)) for step in steps)


def _read_entry(path: str) -> PathEntry:
    status = os.stat(path)
    return PathEntry(path, status.st_mode, status.st_uid)
