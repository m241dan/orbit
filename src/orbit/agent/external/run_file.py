import json
import os
from pathlib import Path

from orbit.agent.domain.server import LocalTls, RunningServer, parse_running
from orbit.agent.external.file_locks import take_flock
from orbit.agent.external.processes import process_alive
from orbit.agent.external.whole_files import write_private
from orbit.protocol.privacy import PRIVATE_DIRECTORY

RUN = "run"
SERVER_FILE = "server.json"
LOCK_FILE = "serve.lock"


class RunFile:
    def __init__(self, state: Path) -> None:
        self.path = state / RUN / SERVER_FILE

    def write(self, url: str, pid: int, tls: LocalTls | None = None) -> None:
        """Raises ``OSError`` when the file can't be written."""
        server = RunningServer(url=url, pid=pid, tls=tls)
        write_private(self.path, json.dumps(server.model_dump(exclude_none=True)) + "\n")

    def read(self) -> RunningServer | None:
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            return None
        return parse_running(text)

    def remove(self) -> None:
        """Remove the file if it names this process, leaving one another serve wrote alone."""
        server = self.read()
        if server is not None and server.pid == os.getpid():
            self.path.unlink(missing_ok=True)


class ServeLock:
    """The serve lock in the ``state`` directory, which one ``orbit serve`` holds from its start,
    before it writes the run file, until it ends; another ``ServeLock`` on the same directory,
    even in the same process, can't take it meanwhile."""

    def __init__(self, state: Path) -> None:
        self.path = state / RUN / LOCK_FILE
        self._fd: int | None = None

    def take(self) -> bool:
        """Whether this took the lock, which another serve may hold. Raises ``OSError`` when the
        lock file can't be made, opened or locked."""
        fd = take_flock(self.path, "", directory_mode=PRIVATE_DIRECTORY)
        if fd is None:
            return False
        self._fd = fd
        return True

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None


def running_server(state: Path) -> RunningServer | None:
    server = RunFile(state).read()
    if server is None or not process_alive(server.pid):
        return None
    return server
