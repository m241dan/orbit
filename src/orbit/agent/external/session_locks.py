import asyncio
import fcntl
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from enum import Enum, auto
from pathlib import Path

from orbit.agent.application.ports import StorageFailed, StoreFailed
from orbit.agent.external.file_locks import take_flock
from orbit.agent.external.sqlite_errors import error_kind
from orbit.execution.cancelling import shielded
from orbit.wording import word_os_error


def check_session_id(session_id: str) -> None:
    if not session_id or Path(session_id).name != session_id:
        raise ValueError(f"Not a session id: {session_id!r}")


def session_file(directory: Path, session_id: str, suffix: str) -> Path:
    """Raises ``ValueError`` for an id that isn't a plain file name."""
    check_session_id(session_id)
    return directory / f"{session_id}{suffix}"


@contextmanager
def locked_dir(directory: Path, operation: int) -> Iterator[None]:
    """Hold a lock of ``operation`` on ``directory`` itself, so that orbits take, let go of and
    check the session locks in it one at a time."""
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, operation)
        yield
    finally:
        os.close(fd)


def _lock_held(lock: Path) -> bool:
    try:
        fd = os.open(lock, os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def _lock_failure(failure: str, lock: Path, error: OSError) -> StorageFailed:
    reason = word_os_error(error)
    return StorageFailed(f"{failure}: {reason}", str(lock), reason, error_kind(error))


class _Taken(Enum):
    CREATED = auto()
    OURS = auto()
    REFUSED = auto()


class SessionLocks:
    """One orbit's session locks in ``directory``: the locks it holds are its own, even against
    another ``SessionLocks`` on the same directory in the same process."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._held: dict[str, int] = {}
        self._held_and_closed_guard = threading.Lock()
        self._closed = False

    async def acquire(self, session_id: str) -> bool:
        """Return ``False`` when another orbit holds the lock.

        Raises :class:`StoreFailed` when the lock can't be taken, as after :meth:`close`.
        Cancelled, it waits for the thread and lets go of a lock the thread created, but not one
        already held.
        """
        taking = asyncio.ensure_future(asyncio.to_thread(self._acquire, session_id))
        try:
            return await shielded(taking) is not _Taken.REFUSED
        except asyncio.CancelledError:
            if taking.exception() is None and taking.result() is _Taken.CREATED:
                with suppress(StoreFailed):
                    await self.release(session_id)
            raise

    async def release(self, session_id: str) -> None:
        """Raises :class:`StoreFailed` when it can't, as after :meth:`close`."""
        if self._closed or session_id in self._held:
            await asyncio.to_thread(self._remove, session_id, "unlock")

    async def remove(self, session_id: str) -> None:
        """Raises :class:`StoreFailed` when it can't, as after :meth:`close`."""
        await asyncio.to_thread(self._remove, session_id, "delete")

    @contextmanager
    def checking(self) -> Iterator[None]:
        """Hold the directory's shared lock, so that :meth:`held_elsewhere` sees no lock half
        taken or let go of. Raises ``OSError`` when the directory can't be locked."""
        with locked_dir(self._directory, fcntl.LOCK_SH):
            yield

    def held_elsewhere(self, session_id: str) -> bool:
        return session_id not in self._held and _lock_held(self.path(session_id))

    def close(self) -> None:
        """Let go of every lock, leaving their files for another orbit to take, and take no more."""
        with self._held_and_closed_guard:
            self._closed = True
            for fd in self._held.values():
                os.close(fd)
            self._held.clear()

    def path(self, session_id: str) -> Path:
        """Raises ``ValueError`` for an id that isn't a plain file name."""
        return session_file(self._directory, session_id, ".lock")

    def _acquire(self, session_id: str) -> _Taken:
        lock = self.path(session_id)
        try:
            lock.parent.mkdir(parents=True, exist_ok=True)
            with locked_dir(lock.parent, fcntl.LOCK_EX):
                return self._take(session_id, lock)
        except OSError as error:
            raise _lock_failure(f"Couldn't lock the session {lock}", lock, error) from error

    def _take(self, session_id: str, lock: Path) -> _Taken:
        with self._held_and_closed_guard:
            if self._closed:
                raise StoreFailed(f"Couldn't lock the session {lock}: the locks are closed")
            if session_id in self._held:
                return _Taken.OURS
            fd = take_flock(lock, str(os.getpid()))
            if fd is None:
                return _Taken.REFUSED
            self._held[session_id] = fd
            return _Taken.CREATED

    def _remove(self, session_id: str, action: str) -> None:
        lock = self.path(session_id)
        try:
            lock.parent.mkdir(parents=True, exist_ok=True)
            with locked_dir(lock.parent, fcntl.LOCK_EX):
                self._let_go(session_id, lock, action)
                lock.unlink(missing_ok=True)
        except OSError as error:
            raise _lock_failure(f"Couldn't {action} the session {lock}", lock, error) from error

    def _let_go(self, session_id: str, lock: Path, action: str) -> None:
        with self._held_and_closed_guard:
            if self._closed:
                raise StoreFailed(f"Couldn't {action} the session {lock}: the locks are closed")
            fd = self._held.pop(session_id, None)
            if fd is not None:
                os.close(fd)
