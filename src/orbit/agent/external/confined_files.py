import contextlib
import errno
import functools
import os
import secrets
import stat
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path

from orbit.agent.domain.command_endings import FileEnds
from orbit.agent.external.whole_files import choose_creation_mode

_ROOT = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_DIRECTORY = _ROOT | os.O_NOFOLLOW
_FILE_REFUSING_FIFO = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


class NotOwnFile(Exception):
    """Raised when a file, or a directory on the way to it, is a symlink or isn't what it should
    be; the message is its name."""


@contextmanager
def open_dir(root: Path, parts: Sequence[str]) -> Iterator[int]:
    """A descriptor of the directory ``parts`` names under ``root``, each part made if it's missing
    and opened without following a symlink, all closed once the block ends. Raises
    :class:`NotOwnFile` when a part is a symlink or not a directory."""
    with _open_dirs(root, parts, _open_child_dir) as directory:
        yield directory


def is_confined_dir(root: Path, relative: Path) -> bool:
    """Whether ``relative`` under ``root`` is a directory, found without following a symlink or
    making anything: a symlink, or a missing name or one under a symlink or a file, isn't one."""
    try:
        with _open_dirs(root, relative.parent.parts, _open_existing_dir) as directory:
            status = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError, NotOwnFile:
        return False
    return stat.S_ISDIR(status.st_mode)


@contextmanager
def _open_dirs(
    root: Path, parts: Sequence[str], open_child: Callable[[int, str], int]
) -> Iterator[int]:
    with ExitStack() as stack:

        def enter(descriptor: int) -> int:
            stack.callback(os.close, descriptor)
            return descriptor

        yield functools.reduce(
            lambda parent, part: enter(open_child(parent, part)),
            parts,
            enter(os.open(root, _ROOT)),
        )


def read_text_at(directory: int, name: str) -> str | None:
    """The UTF-8 text of the regular file ``name`` in the directory open as ``directory``, if
    it's there. Raises :class:`NotOwnFile` when it's a symlink or not a regular file, and
    :class:`UnicodeDecodeError` when it isn't UTF-8."""
    descriptor = _open_regular(directory, name)
    if descriptor is None:
        return None
    with os.fdopen(descriptor, "rb") as file:
        return file.read().decode("utf-8")


def write_whole_at(directory: int, name: str, text: str) -> None:
    """Write ``text`` whole to the file ``name`` in the directory open as ``directory``, keeping
    the mode of the file it replaces. Raises :class:`NotOwnFile` when ``name`` is there but isn't a
    regular file; the temporary file is removed on any failure."""
    mode = _find_mode_at(directory, name)
    temporary = f".{name}.{secrets.token_hex(8)}"
    descriptor = os.open(temporary, _NEW, choose_creation_mode(mode), dir_fd=directory)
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
    with open_dir(root, relative.parent.parts) as directory:
        return read_text_at(directory, relative.name)


def measure_confined(root: Path, relative: Path) -> int | None:
    """The size in bytes of the regular file ``relative`` under ``root``, if it's there, found
    without opening it. Raises :class:`NotOwnFile` as :func:`read_confined` does."""
    with open_dir(root, relative.parent.parts) as directory:
        try:
            status = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(status.st_mode):
            raise NotOwnFile(relative.name)
        return status.st_size


def read_confined_head(root: Path, relative: Path, max_bytes: int) -> bytes | None:
    """At most ``max_bytes`` from the start of the regular file ``relative`` under ``root``, if
    it's there. Raises :class:`NotOwnFile` as :func:`read_confined` does."""
    with open_dir(root, relative.parent.parts) as directory:
        descriptor = _open_regular(directory, relative.name)
        if descriptor is None:
            return None
        with os.fdopen(descriptor, "rb") as file:
            return file.read(max_bytes)


def read_confined_ends(root: Path, relative: Path, end_bytes: int) -> FileEnds | None:
    """At most ``end_bytes`` from each end of the regular file ``relative`` under ``root``, the
    tail starting after the head, if it's there. Raises :class:`NotOwnFile` as
    :func:`read_confined` does."""
    with open_dir(root, relative.parent.parts) as directory:
        descriptor = _open_regular(directory, relative.name)
        if descriptor is None:
            return None
        with os.fdopen(descriptor, "rb") as file:
            size = os.fstat(file.fileno()).st_size
            head = file.read(end_bytes)
            tail_start = max(len(head), size - end_bytes)
            tail = os.pread(file.fileno(), end_bytes, tail_start)
            return FileEnds(head, tail, max(size, tail_start + len(tail)))


def write_confined(root: Path, relative: Path, text: str) -> None:
    with open_dir(root, relative.parent.parts) as directory:
        write_whole_at(directory, relative.name, text)


def update_confined(root: Path, relative: Path, update: Callable[[str | None], str | None]) -> None:
    """Replace the text of the file ``relative`` under ``root`` with what ``update`` makes of it,
    through one opening of its directory; ``None`` leaves the file as it is."""
    with open_dir(root, relative.parent.parts) as directory:
        updated = update(read_text_at(directory, relative.name))
        if updated is not None:
            write_whole_at(directory, relative.name, updated)


def _open_child_dir(parent: int, name: str) -> int:
    with contextlib.suppress(FileExistsError):
        os.mkdir(name, dir_fd=parent)
    return _open_own(parent, name, _DIRECTORY)


def _open_existing_dir(parent: int, name: str) -> int:
    return _open_own(parent, name, _DIRECTORY)


def _open_regular(directory: int, name: str) -> int | None:
    try:
        descriptor = _open_own(directory, name, _FILE_REFUSING_FIFO)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise NotOwnFile(name)
    return descriptor


def _open_own(directory: int, name: str, flags: int) -> int:
    try:
        return os.open(name, flags, dir_fd=directory)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise NotOwnFile(name) from error
        raise


def _find_mode_at(directory: int, name: str) -> int | None:
    try:
        status = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(status.st_mode):
        raise NotOwnFile(name)
    return stat.S_IMODE(status.st_mode)
