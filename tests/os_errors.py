import errno
import os
from pathlib import Path

DENIED = os.strerror(errno.EACCES)


def deny(path: Path | str) -> PermissionError:
    return PermissionError(errno.EACCES, DENIED, str(path))
