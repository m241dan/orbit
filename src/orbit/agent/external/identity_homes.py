"""Each identity's runtime state, under ``<state>/homes/<identity>/<runtime>/``: the directories
and files its binds need, owner-only, and, until it's seeded, a copy of orbit's own user's login
files for the runtime, left in place where they are. What a file holds is never logged, traced
or put in an error."""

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

PRIVATE_FILE = 0o600
"""The mode of every file in an identity's state."""

PRIVATE_DIRECTORY = 0o700
"""The mode of every directory of an identity's state."""

SEEDED = ".seeded"
"""The empty file, in a runtime's state and never bound, made once every seed was copied: a
login file can't say it, as each is made empty to be bound and Kiro writes its tables into its
empty database."""

SEEDING = ".seeding"
"""The file, in a runtime's state and never bound, locked while it's seeded, so one seeding
waits for another rather than emptying a database already in use."""

SQLITE_COMPANIONS = ("-wal", "-shm")
"""The suffixes of the write-ahead log and shared memory SQLite keeps beside a database."""


class IdentityHomes:
    """The runtime states of identities under orbit's state directory ``state_dir``, seeded from
    the home of orbit's own user, ``own_home``."""

    def __init__(self, state_dir: Path, own_home: Path) -> None:
        self._state_dir = state_dir
        self._own_home = own_home

    async def prepare(self, identity: str, runtime: str) -> str:
        """The root of ``identity``'s runtime state, with every source of ``runtime``'s binds
        made and, until it's seeded, orbit's own user's login copied in; while orbit's user has
        no login, the state's login file stays empty, and the next call tries again.

        Raises :class:`IdentityStateFailed` when it can't be made or seeded.
        """
        return await asyncio.to_thread(self._prepare, identity, runtime)

    def _prepare(self, identity: str, runtime: str) -> str:
        """What :meth:`prepare` returns, made in this thread."""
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


def _word_error(error: OSError | sqlite3.Error) -> str | None:
    """What went wrong, in ``error``'s words, which never quote a file."""
    return error.strerror if isinstance(error, OSError) else str(error)


def _make_private_directories(base: Path, path: Path) -> Path:
    """``path``, under the existing ``base``, with each directory from ``base`` down made
    owner-only, one already made, even by a racing call, kept."""
    parts = path.relative_to(base).parts
    for directory in (base.joinpath(*parts[:end]) for end in range(1, len(parts) + 1)):
        directory.mkdir(mode=PRIVATE_DIRECTORY, exist_ok=True)
        os.chmod(directory, PRIVATE_DIRECTORY)
    return path


def _copy_seeds(own_home: Path, state: Path, layout: StateLayout) -> None:
    """Copy into ``state`` each of ``layout``'s seeds from ``own_home``, owner-only, in order,
    the login last, and mark it seeded, unless it's seeded already, even by a seeding it
    waited for, or ``own_home`` has no login."""
    with _hold_lock(state / SEEDING):
        if _is_seeding_due(own_home, state, layout):
            for seed in layout.seeds:
                _copy_seed(own_home, state, seed)
            _make_empty_file(state / SEEDED)


def _is_seeding_due(own_home: Path, state: Path, layout: StateLayout) -> bool:
    """Whether ``state`` isn't seeded yet and ``own_home`` has ``layout``'s login to seed it."""
    return not (state / SEEDED).exists() and (own_home / layout.seeds[-1].source).is_file()


@contextmanager
def _hold_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on the file ``path``, made owner-only if need be, waiting for
    whoever holds it."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, PRIVATE_FILE)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _copy_seed(own_home: Path, state: Path, seed: StateSeed) -> None:
    """Copy ``seed`` from ``own_home`` into ``state``."""
    target = state / seed.target
    _make_private_directories(state, target.parent)
    _copy_form(own_home / seed.source, target, seed.form)


def _copy_form(source: Path, target: Path, form: SeedForm) -> None:
    """Copy ``source`` to ``target`` as ``form`` says."""
    match form:
        case "file":
            _replace_private(target, lambda copy: shutil.copyfile(source, copy))
        case "sqlite":
            _copy_database(source, target)
        case _:
            assert_never(form)


def _copy_database(source: Path, target: Path) -> None:
    """Copy the SQLite database ``source``, its write-ahead log folded in, from one moment, to
    ``target``, owner-only, first emptying ``target``'s own log and shared memory so neither is
    applied to the copy."""
    for suffix in SQLITE_COMPANIONS:
        _replace_private(target.with_name(target.name + suffix), lambda copy: None)
    _replace_private(target, lambda copy: _write_backup(source, copy))


def _write_backup(source: Path, copy: Path) -> None:
    """Write the SQLite database ``source``, as one read of it sees it, into ``copy``."""
    reading = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
    with closing(reading), closing(sqlite3.connect(copy)) as writing:
        reading.backup(writing)


def _replace_private(target: Path, write: Callable[[Path], object]) -> None:
    """Replace ``target`` once whole with a file, owner-only, that ``write`` fills."""
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    os.close(descriptor)
    try:
        write(Path(temporary))
        os.chmod(temporary, PRIVATE_FILE)
        os.replace(temporary, target)
    finally:
        # Gone once it has replaced the target; left only by a copy that failed.
        Path(temporary).unlink(missing_ok=True)


def _make_bind_sources(state: Path, layout: StateLayout) -> None:
    """Make ``layout``'s directories and empty placeholder files in ``state`` that aren't there
    yet, owner-only."""
    for directory in layout.directories:
        _make_private_directories(state, state / directory)
    for placeholder in layout.placeholders:
        _make_empty_file(state / placeholder)


def _make_empty_file(path: Path) -> None:
    """Make the empty file ``path``, owner-only, unless something, even a racing call's file, is
    there already."""
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, PRIVATE_FILE)
    except FileExistsError:
        return
    os.close(descriptor)
    os.chmod(path, PRIVATE_FILE)
