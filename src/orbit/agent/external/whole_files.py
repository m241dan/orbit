import os
import secrets
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

PRIVATE = 0o600


def write_whole(path: Path, text: str, mode: int | None = None) -> None:
    """Replace ``path`` only once ``text`` is whole and on disk, with ``mode``, or else the mode of
    the file it replaces. Raises ``OSError`` when it can't."""
    with replacing(path, mode) as temporary:
        _write_synced(temporary, text)


def write_private(path: Path, text: str) -> None:
    """Write as :func:`write_whole` does, for the owner alone. Raises ``OSError`` when it
    can't."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_whole(path, text, PRIVATE)


def create_private(path: Path, text: str) -> None:
    """Write as :func:`write_private` does, the first of several writers winning. Raises
    ``FileExistsError`` if there is a file already, and ``OSError`` when it can't."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    create_whole(path, text, PRIVATE)


def create_whole(path: Path, text: str, mode: int | None = None) -> None:
    """Write as :func:`write_whole` does, the first of several writers winning. Raises
    ``FileExistsError`` if there is a file already, and ``OSError`` when it can't."""
    temporary = _create_beside(path, mode)
    try:
        _write_synced(temporary, text)
        os.link(temporary, path)
    finally:
        temporary.unlink()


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


def _create_beside(path: Path, mode: int | None) -> Path:
    if mode is None:
        mode = _mode_of(path)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(temporary, flags, 0o666 if mode is None else PRIVATE)
    try:
        if mode is not None:
            os.fchmod(descriptor, mode)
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


def _write_synced(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())


def _write_synced_bytes(path: Path, data: bytes) -> None:
    with path.open("wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
