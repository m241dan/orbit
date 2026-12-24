import asyncio
import fcntl
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import assert_never

from orbit.agent.application.ports import IdentityStateFailed
from orbit.agent.domain.mounts import (
    SeedForm,
    StateLayout,
    StateSeed,
    find_identity_root,
    find_state_layout,
)
from orbit.wording import word_os_error

PRIVATE_FILE = 0o600

PRIVATE_DIRECTORY = 0o700

SEEDED = ".seeded"

SEEDING = ".seeding"

SQLITE_COMPANIONS = ("-wal", "-shm")


class IdentityHomes:
    def __init__(self, state_dir: Path, own_home: Path) -> None:
        self._state_dir = state_dir
        self._own_home = own_home

    async def prepare(self, identity: str, runtime: str) -> str:
        """The root of ``identity``'s runtime state, made and, until it's seeded, given orbit's
        own user's login; while that user has no login, the next call tries again. Raises
        :class:`IdentityStateFailed` when it can't be made or seeded."""
        return await asyncio.to_thread(self._prepare, identity, runtime)

    def _prepare(self, identity: str, runtime: str) -> str:
        root = Path(find_identity_root(str(self._state_dir), identity))
        layout = find_state_layout(runtime)
        try:
            state = _make_private_directories(self._state_dir, root / runtime)
            if layout.seeds:
                _copy_seeds(self._own_home, state, layout)
            _make_bind_sources(state, layout)
        except (OSError, sqlite3.Error) as error:
            raise IdentityStateFailed(
                f"Couldn't prepare {identity}'s {runtime} state in {root}: {_word_error(error)}"
            ) from None
        return str(root)


def _word_error(error: OSError | sqlite3.Error) -> str:
    return word_os_error(error) if isinstance(error, OSError) else str(error)


def _make_private_directories(base: Path, path: Path) -> Path:
    parts = path.relative_to(base).parts
    for directory in (base.joinpath(*parts[:end]) for end in range(1, len(parts) + 1)):
        directory.mkdir(mode=PRIVATE_DIRECTORY, exist_ok=True)
        os.chmod(directory, PRIVATE_DIRECTORY)
    return path


def _copy_seeds(own_home: Path, state: Path, layout: StateLayout) -> None:
    with _hold_lock(state / SEEDING):
        if _is_seeding_due(own_home, state, layout):
            for seed in layout.seeds:
                _copy_seed(own_home, state, seed)
            _make_empty_file(state / SEEDED)


def _is_seeding_due(own_home: Path, state: Path, layout: StateLayout) -> bool:
    return not (state / SEEDED).exists() and (own_home / layout.seeds[-1].source).is_file()


@contextmanager
def _hold_lock(path: Path) -> Iterator[None]:
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, PRIVATE_FILE)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _copy_seed(own_home: Path, state: Path, seed: StateSeed) -> None:
    target = state / seed.target
    _make_private_directories(state, target.parent)
    _copy_form(own_home / seed.source, target, seed.form)


def _copy_form(source: Path, target: Path, form: SeedForm) -> None:
    match form:
        case "file":
            _replace_private(target, lambda copy: shutil.copyfile(source, copy))
        case "sqlite":
            _copy_database(source, target)
        case _:
            assert_never(form)


def _copy_database(source: Path, target: Path) -> None:
    for suffix in SQLITE_COMPANIONS:
        _replace_private(target.with_name(target.name + suffix), lambda copy: None)
    _replace_private(target, lambda copy: _write_backup(source, copy))


def _write_backup(source: Path, copy: Path) -> None:
    reading = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
    with closing(reading), closing(sqlite3.connect(copy)) as writing:
        reading.backup(writing)


def _replace_private(target: Path, write: Callable[[Path], object]) -> None:
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    os.close(descriptor)
    try:
        write(Path(temporary))
        os.chmod(temporary, PRIVATE_FILE)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _make_bind_sources(state: Path, layout: StateLayout) -> None:
    for directory in layout.directories:
        _make_private_directories(state, state / directory)
    for placeholder in layout.placeholders:
        _make_empty_file(state / placeholder)


def _make_empty_file(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, PRIVATE_FILE)
    except FileExistsError:
        return
    os.close(descriptor)
    os.chmod(path, PRIVATE_FILE)
