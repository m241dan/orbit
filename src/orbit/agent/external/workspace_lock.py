import os
from pathlib import Path

from orbit.agent.domain.ownership import WorkspaceOwner, owner_text, parse_owner
from orbit.agent.external.file_locks import rewrite, take_flock

LOCK_FILE = "workspace.lock"


class WorkspaceLock:
    """Each stands for one orbit: another ``WorkspaceLock`` on the same directory, even in the
    same process, can't take it while this holds it; the kernel lets go when the process ends."""

    def __init__(self, directory: Path) -> None:
        self.path = directory / LOCK_FILE
        self._fd: int | None = None
        self._url: str | None = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    def take(self) -> WorkspaceOwner | None:
        """Raises ``OSError`` when the lock file can't be made, opened or written."""
        fd = take_flock(self.path, owner_text(WorkspaceOwner(pid=os.getpid(), url=self._url)))
        if fd is None:
            return self.owner()
        self._fd = fd
        return None

    def announce(self, url: str) -> None:
        """Name ``url`` as the owner's now, if this holds the lock, and once it takes it later.
        Raises ``OSError`` when it can't be written."""
        self._url = url
        if self._fd is not None:
            rewrite(self._fd, owner_text(WorkspaceOwner(pid=os.getpid(), url=url)))

    def owner(self) -> WorkspaceOwner:
        try:
            return parse_owner(self.path.read_text(encoding="utf-8"))
        except OSError, UnicodeDecodeError:
            return WorkspaceOwner()

    def close(self) -> None:
        """Let go of the lock, leaving its file for another orbit to take."""
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
