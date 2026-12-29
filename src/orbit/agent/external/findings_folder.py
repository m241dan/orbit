import errno
import os
import stat

from orbit.agent.application.ports import FindingsUnread
from orbit.agent.domain.background_findings import (
    FINDINGS_FOLDER,
    MAX_FINDING_BYTES,
    NO_FINDINGS,
    FindingFile,
    FindingsRead,
    choose_finding_names,
    collect_findings,
    parse_finding,
    parse_finding_key,
)
from orbit.wording import word_os_error

_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC

_REFUSED_FOLDER = FindingsRead((), (FINDINGS_FOLDER,), "whole")


def read_findings_folder(path: str) -> FindingsRead:
    """Read the findings folder at ``path`` as untrusted, blocking: only regular files directly
    in it, never through a symlink. A missing folder is an empty, whole read; one that's a
    symlink or no directory is skipped whole. Raises :class:`FindingsUnread` when it exists but
    can't be listed."""
    try:
        folder = os.open(path, _FOLDER_FLAGS)
    except FileNotFoundError:
        return NO_FINDINGS
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            return _REFUSED_FOLDER
        raise FindingsUnread(f"Couldn't open {path}: {word_os_error(error)}") from error
    try:
        return _read_open_folder(path, folder)
    finally:
        os.close(folder)


def _read_open_folder(path: str, folder: int) -> FindingsRead:
    try:
        entries = _list_entries(folder)
    except OSError as error:
        raise FindingsUnread(f"Couldn't list {path}: {word_os_error(error)}") from error
    chosen = choose_finding_names(entries)
    read = ((name, _read_entry(folder, name, entries[name])) for name in chosen.names)
    return collect_findings(read, chosen.extent)


def _list_entries(folder: int) -> dict[str, bool]:
    with os.scandir(folder) as entries:
        return {entry.name: entry.is_file(follow_symlinks=False) for entry in entries}


def _read_entry(folder: int, name: str, is_file: bool) -> FindingFile | None:
    key = parse_finding_key(name)
    if key is None or not is_file:
        return None
    data = _read_regular_file(folder, name)
    return None if data is None else parse_finding(key, data)


def _read_regular_file(folder: int, name: str) -> bytes | None:
    try:
        opened = os.open(name, _FILE_FLAGS, dir_fd=folder)
    except OSError:
        return None
    with os.fdopen(opened, "rb") as file:
        try:
            return file.read(MAX_FINDING_BYTES + 1) if _is_regular(opened) else None
        except OSError:
            return None


def _is_regular(descriptor: int) -> bool:
    return stat.S_ISREG(os.fstat(descriptor).st_mode)
