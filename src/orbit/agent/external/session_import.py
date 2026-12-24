import asyncio
import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from orbit.agent.application.ports import StorageFailed
from orbit.agent.domain.repository_state import parse_review_count
from orbit.agent.domain.reviews import SuperReviewCount
from orbit.agent.domain.sessions import Unreadable, parse_record
from orbit.agent.external.session_files import REVIEWS, SESSIONS
from orbit.agent.external.session_locks import SessionLocks
from orbit.agent.external.sqlite_store import NewRows, SessionRow, WorkspaceStore
from orbit.wording import word_os_error

IMPORTED = f"{SESSIONS}.imported"
REVIEWS_IMPORTED = f"{REVIEWS}.imported"
NOT_UTF_8 = "This session file isn't UTF-8:\n"


class ImportBlocked(Exception):
    pass


class _FolderGone(Exception):
    pass


@dataclass(frozen=True)
class Imported:
    count: int
    folder: str


async def import_session_files(store: WorkspaceStore, legacy_dir: Path) -> Imported | None:
    """Return none when there's no ``sessions`` folder, or another orbit imports it first.

    Raises :class:`ImportBlocked`, having imported nothing, when an orbit has one of the sessions
    open, the files can't be read or renamed, or the database fails.
    """
    sessions = legacy_dir / SESSIONS
    if not await asyncio.to_thread(sessions.is_dir):
        return None
    retired: list[str] = []
    try:
        count = await store.insert_new(
            partial(_checked, legacy_dir), partial(_retired, legacy_dir, retired)
        )
    except _FolderGone:
        return None
    except StorageFailed as failed:
        message = f"Couldn't import the sessions in {sessions}: {failed.error}"
        raise ImportBlocked(message) from failed
    return Imported(count, retired[0])


@contextmanager
def _checked(legacy_dir: Path) -> Iterator[NewRows]:
    """Hold the sessions folder's lock until the block is left, so no orbit can open a session
    there in the meantime."""
    sessions = legacy_dir / SESSIONS
    with ExitStack() as stack:
        locks = SessionLocks(sessions)
        try:
            stack.enter_context(locks.checking())
            held = [path for path in sessions.glob("*.lock") if locks.held_elsewhere(path.stem)]
        except FileNotFoundError as error:
            raise _FolderGone from error
        except OSError as error:
            raise ImportBlocked(
                f"Couldn't check the sessions in {sessions}: {word_os_error(error)}"
            ) from error
        if held:
            raise ImportBlocked(
                f"Can't import the sessions in {sessions}: an orbit still has a session there "
                "open. Close it and try again."
            )
        yield _read(legacy_dir)


def _read(legacy_dir: Path) -> NewRows:
    sessions = legacy_dir / SESSIONS
    try:
        rows = tuple(_row(path) for path in sorted(sessions.glob("*.json")))
        return NewRows(rows, _review_count(legacy_dir / REVIEWS))
    except OSError as error:
        raise ImportBlocked(
            f"Couldn't read the sessions in {sessions}: {word_os_error(error)}"
        ) from error


def _row(path: Path) -> SessionRow:
    text = _text(path)
    record = parse_record(text)
    if isinstance(record, Unreadable):
        return SessionRow(path.stem, path.stem, "", text)
    return SessionRow(path.stem, record.name, record.last_active.isoformat(), text)


def _text(path: Path) -> str:
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return NOT_UTF_8 + data.decode("utf-8", errors="replace")


def _review_count(path: Path) -> SuperReviewCount | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    return parse_review_count(text)


@contextmanager
def _retired(legacy_dir: Path, retired: list[str]) -> Iterator[None]:
    """Rename ``legacy_dir``'s sessions folder and review count as imported, and back if the
    block fails."""
    sessions = legacy_dir / SESSIONS
    if not os.path.lexists(sessions):
        raise _FolderGone
    with ExitStack() as stack:
        folder = _find_free_path(legacy_dir / IMPORTED)
        stack.enter_context(_moved(sessions, folder))
        _retire_reviews(stack, legacy_dir)
        retired.append(folder.name)
        yield


def _retire_reviews(stack: ExitStack, legacy_dir: Path) -> None:
    reviews = legacy_dir / REVIEWS
    if reviews.exists():
        stack.enter_context(_moved(reviews, _find_free_path(legacy_dir / REVIEWS_IMPORTED)))


def _find_free_path(path: Path) -> Path:
    free, number = path, 1
    while os.path.lexists(free):
        number += 1
        free = path.with_name(f"{path.name}-{number}")
    return free


@contextmanager
def _moved(source: Path, target: Path) -> Iterator[None]:
    """Rename ``source`` to ``target``, and back if the block fails."""
    try:
        source.rename(target)
    except OSError as error:
        raise ImportBlocked(
            f"Couldn't rename {source} to {target}: {word_os_error(error)}"
        ) from error
    try:
        yield
    except BaseException as error:
        try:
            target.rename(source)
        except OSError as undo:
            raise ImportBlocked(
                f"Couldn't rename {target} back to {source}: {word_os_error(undo)}"
            ) from error
        raise
