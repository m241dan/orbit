import os
import secrets
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from orbit.protocol.privacy import PRIVATE_DIRECTORY, PRIVATE_FILE, SHARED_FILE


def write_whole(path: Path, text: str, mode: int | None = None) -> None:
    """Replace ``path`` only once ``text`` is whole and on disk, with ``mode``, or else the mode of
    the file it replaces. Raises ``OSError`` when it can't."""
    with replacing(path, mode) as temporary:
        _write_synced_bytes(temporary, text.encode("utf-8"))


def write_private(path: Path, text: str) -> None:
    """Write as :func:`write_whole` does, for the owner alone. Raises ``OSError`` when it
    can't."""
    path.parent.mkdir(mode=PRIVATE_DIRECTORY, parents=True, exist_ok=True)
    write_whole(path, text, PRIVATE_FILE)


def create_private(path: Path, text: str) -> None:
    """Write as :func:`write_private` does, the first of several writers winning. Raises
    ``FileExistsError`` if there is a file already, and ``OSError`` when it can't."""
    path.parent.mkdir(mode=PRIVATE_DIRECTORY, parents=True, exist_ok=True)
    create_whole(path, text, PRIVATE_FILE)


def create_whole(path: Path, text: str, mode: int | None = None) -> None:
    """Write as :func:`write_whole` does, the first of several writers winning. Raises
    ``FileExistsError`` if there is a file already, and ``OSError`` when it can't."""
    create_whole_bytes(path, text.encode("utf-8"), mode)


def create_whole_bytes(path: Path, data: bytes, mode: int | None = None) -> None:
    """Write as :func:`create_whole` does. Raises ``FileExistsError`` if there is a file
    already, and ``OSError`` when it can't."""
    temporary = _create_beside(path, mode)
    try:
        _write_synced_bytes(temporary, data)
        os.link(temporary, path)
    finally:
        temporary.unlink()


@contextmanager
def replacing(path: Path, mode: int | None = None) -> Iterator[Path]:
    """A temporary file that replaces ``path`` once the block ends; it's removed if the block or
    the replacing fails."""
    temporary = _create_beside(path, mode)
    try:
        yield temporary
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def choose_creation_mode(mode: int | None) -> int:
    return SHARED_FILE if mode is None else PRIVATE_FILE


def _create_beside(path: Path, mode: int | None) -> Path:
    applied_mode = _mode_of(path) if mode is None else mode
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(temporary, flags, choose_creation_mode(applied_mode))
    try:
        if applied_mode is not None:
            os.fchmod(descriptor, applied_mode)
    except BaseException:
        temporary.unlink()
        raise
    finally:
        os.close(descriptor)
    return temporary


def _mode_of(path: Path) -> int | None:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return None


def _write_synced_bytes(path: Path, data: bytes) -> None:
    with path.open("wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
