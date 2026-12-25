import fcntl
import os
from pathlib import Path

from orbit.protocol.privacy import PRIVATE_FILE, SHARED_DIRECTORY


def take_flock(
    path: Path, text: str, mode: int = PRIVATE_FILE, directory_mode: int = SHARED_DIRECTORY
) -> int | None:
    """A descriptor holding an exclusive lock on the file ``path`` until it's closed or its
    process ends; none when another open file holds the lock. Raises :class:`OSError` when the
    file or its directory can't be made, opened, locked or written."""
    path.parent.mkdir(mode=directory_mode, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, mode)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rewrite(fd, text)
    except BlockingIOError:
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise
    return fd


def rewrite(fd: int, text: str) -> None:
    os.ftruncate(fd, 0)
    data = text.encode()
    written = 0
    while written < len(data):
        written += os.pwrite(fd, data[written:], written)
