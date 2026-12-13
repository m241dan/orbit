"""Files under a directory, read and written through descriptors opened without following
symlinks, so neither a symlink on the way nor one swapped in after a check leads outside it.

Each directory on the way is opened relative to the one above it, and the file relative to the
last, so what a path names is decided as it's opened, once, rather than checked first and
opened again later. A file is written whole: through a temporary file in the same directory,
renamed over it within that directory once it's on disk.
"""

import contextlib
import errno
import functools
import os
import secrets
import stat
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path

_ROOT = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_DIRECTORY = _ROOT | os.O_NOFOLLOW
# Non-blocking, so a FIFO planted where the file should be is refused rather than waited on.
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


class NotOwnFile(Exception):
    """A file, or a directory on the way to it, is a symlink or isn't what it should be; the
    message is its name."""


@contextmanager
def open_dir(root: Path, parts: Sequence[str]) -> Iterator[int]:
    """A descriptor of the directory ``parts`` names under ``root``, each part made if it's
    missing and opened, relative to the one above it, without following a symlink; it and the
    ones above it are closed once the block ends. ``root`` itself is trusted.

    Raises ``NotOwnFile`` when a part is a symlink or not a directory, and ``OSError`` when one
    can't be made or opened.
    """
    with ExitStack() as stack:

        def enter(descriptor: int) -> int:
            stack.callback(os.close, descriptor)
            return descriptor

        yield functools.reduce(
            lambda parent, part: enter(_open_child_dir(parent, part)),
            parts,
            enter(os.open(root, _ROOT)),
        )


def read_text_at(directory: int, name: str) -> str | None:
    """The UTF-8 text of the regular file ``name`` in the directory open as ``directory``; none
    when it's missing.

    Raises ``NotOwnFile`` when it's a symlink or not a regular file, ``OSError`` when it can't
    be read and ``UnicodeDecodeError`` when it isn't UTF-8.
    """
    try:
        descriptor = _open_own(directory, name, _FILE)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise NotOwnFile(name)
    with os.fdopen(descriptor, "rb") as file:
        return file.read().decode("utf-8")


def write_whole_at(directory: int, name: str, text: str) -> None:
    """Write ``text`` to the file ``name`` in the directory open as ``directory``, through a
    temporary file beside it that replaces it only once it's whole and on disk, keeping the mode
    of the file it replaces, or else the one the umask gives a new file.

    Raises ``NotOwnFile`` when ``name`` is there but isn't a regular file, and ``OSError`` when
    it can't be written; the temporary file is removed on any failure.
    """
    mode = _find_mode_at(directory, name)
    temporary = f".{name}.{secrets.token_hex(8)}"
    descriptor = os.open(temporary, _NEW, 0o666 if mode is None else 0o600, dir_fd=directory)
    try:
        with os.fdopen(descriptor, "wb") as file:
            if mode is not None:
                os.fchmod(file.fileno(), mode)
            file.write(text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=directory)
        raise


def read_confined(root: Path, relative: Path) -> str | None:
    """The text of the file ``relative`` under ``root``, read as :func:`read_text_at` reads it
    through the directories :func:`open_dir` opens; none when it's missing."""
    with open_dir(root, relative.parent.parts) as directory:
        return read_text_at(directory, relative.name)


def write_confined(root: Path, relative: Path, text: str) -> None:
    """Write ``text`` to the file ``relative`` under ``root``, as :func:`write_whole_at` writes
    it, through the directories :func:`open_dir` opens."""
    with open_dir(root, relative.parent.parts) as directory:
        write_whole_at(directory, relative.name, text)


def update_confined(root: Path, relative: Path, update: Callable[[str | None], str | None]) -> None:
    """Replace the text of the file ``relative`` under ``root`` with what ``update`` makes of
    it (``None`` for a missing file), unless that's ``None``; read and written as
    :func:`read_confined` and :func:`write_confined` do, through one opening of its directory."""
    with open_dir(root, relative.parent.parts) as directory:
        updated = update(read_text_at(directory, relative.name))
        if updated is not None:
            write_whole_at(directory, relative.name, updated)


def _open_child_dir(parent: int, name: str) -> int:
    """A descriptor of the directory ``name`` in the directory open as ``parent``, made if it's
    missing, opened without following a symlink."""
    with contextlib.suppress(FileExistsError):
        os.mkdir(name, dir_fd=parent)
    return _open_own(parent, name, _DIRECTORY)


def _open_own(directory: int, name: str, flags: int) -> int:
    """A descriptor of ``name`` in the directory open as ``directory``, opened with ``flags``,
    which refuse a symlink.

    Raises ``NotOwnFile`` when it's a symlink, or not the directory ``flags`` ask for.
    """
    try:
        return os.open(name, flags, dir_fd=directory)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise NotOwnFile(name) from error
        raise


def _find_mode_at(directory: int, name: str) -> int | None:
    """The permission bits of the regular file ``name`` in the directory open as
    ``directory``; none when it's missing.

    Raises ``NotOwnFile`` when it's there but isn't a regular file.
    """
    try:
        status = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(status.st_mode):
        raise NotOwnFile(name)
    return stat.S_IMODE(status.st_mode)
