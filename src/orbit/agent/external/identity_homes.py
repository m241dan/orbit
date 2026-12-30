import asyncio
import fcntl
import os
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import assert_never

from orbit.agent.application.ports import IdentityStateFailed
from orbit.agent.domain.mounts import (
    AGENT_IDENTITY,
    RunKey,
    StateLayout,
    StateSeed,
    find_conversation_root,
    find_identity_root,
    find_run_conversation_root,
    find_run_conversations,
    find_run_folder,
    find_state_layout,
    find_workspace_conversations,
    is_run_key_valid,
)
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.external.moved_dirs import remove_moved_aside
from orbit.agent.external.sqlite_backup import WAL_FILE_ENDINGS
from orbit.agent.external.whole_files import replacing
from orbit.protocol.privacy import PRIVATE_DIRECTORY, PRIVATE_FILE
from orbit.wording import word_error

SEEDED = ".seeded"

SEEDING = ".seeding"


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
                f"Couldn't prepare {identity}'s {runtime} state in {root}: {word_error(error)}"
            ) from None
        return str(root)

    async def prepare_conversations(
        self, identity: str, runtime: str, workspace_id: str, role: str
    ) -> str:
        """The folder keeping ``role``'s ``runtime`` conversations in ``workspace_id``, made with
        every directory private to orbit's user. Raises :class:`IdentityStateFailed` when
        ``workspace_id`` or ``role`` isn't one path segment, or the folder can't be made."""
        return await asyncio.to_thread(
            self._prepare_conversations, identity, runtime, workspace_id, role
        )

    def _prepare_conversations(
        self, identity: str, runtime: str, workspace_id: str, role: str
    ) -> str:
        if not (is_path_segment(workspace_id) and is_path_segment(role)):
            raise IdentityStateFailed(
                f"Couldn't keep {role!r}'s conversations in workspace {workspace_id!r}:"
                " each must be one path segment"
            )
        identity_root = find_identity_root(str(self._state_dir), identity)
        root = find_conversation_root(identity_root, workspace_id, role, runtime)
        return self._make_conversation_folder(identity, runtime, Path(root))

    async def prepare_run_conversation(self, identity: str, runtime: str, run: RunKey) -> str:
        """The folder keeping ``run``'s ``runtime`` conversation, made with every directory
        private to orbit's user. Raises :class:`IdentityStateFailed` when ``run``'s orbit,
        workspace or run id isn't one path segment, or the folder can't be made."""
        return await asyncio.to_thread(self._prepare_run_conversation, identity, runtime, run)

    def _prepare_run_conversation(self, identity: str, runtime: str, run: RunKey) -> str:
        _check_run(run)
        identity_root = find_identity_root(str(self._state_dir), identity)
        root = find_run_conversation_root(identity_root, run, runtime)
        return self._make_conversation_folder(identity, runtime, Path(root))

    def _make_conversation_folder(self, identity: str, runtime: str, root: Path) -> str:
        try:
            _make_private_directories(self._state_dir, root)
            for path in find_state_layout(runtime).conversations:
                _make_private_directories(root, root / path.source)
        except OSError as error:
            raise IdentityStateFailed(
                f"Couldn't prepare {identity}'s {runtime} conversations in {root}:"
                f" {word_error(error)}"
            ) from None
        return str(root)

    async def remove_run_conversation(self, identity: str, run: RunKey) -> None:
        """Remove ``run``'s folder as :func:`remove_moved_aside` does, if there is one. Raises
        :class:`IdentityStateFailed` when ``run``'s orbit, workspace or run id isn't one path
        segment, or the folder can't be removed."""
        _check_run(run)
        identity_root = find_identity_root(str(self._state_dir), identity)
        folder = Path(find_run_folder(identity_root, run))
        await asyncio.to_thread(_remove_folder, identity, folder)

    async def remove_run_conversations(self, identity: str, orbit_id: str) -> None:
        """Remove the folder of every run of orbit ``orbit_id`` as :func:`remove_moved_aside`
        does, if there are any, leaving other orbits' runs. Raises :class:`IdentityStateFailed`
        when ``orbit_id`` isn't one path segment, or they can't be removed."""
        if not is_path_segment(orbit_id):
            raise IdentityStateFailed(
                f"Couldn't remove orbit {orbit_id!r}'s run conversations: it must be one path"
                " segment"
            )
        identity_root = find_identity_root(str(self._state_dir), identity)
        runs = Path(find_run_conversations(identity_root, orbit_id))
        await asyncio.to_thread(_remove_folder, identity, runs)


def _check_run(run: RunKey) -> None:
    if not is_run_key_valid(run):
        raise IdentityStateFailed(
            f"Couldn't keep run {run.run_id!r}'s conversation in workspace {run.workspace_id!r}"
            f" of orbit {run.orbit_id!r}: each must be one path segment"
        )


def _remove_folder(identity: str, folder: Path) -> None:
    try:
        remove_moved_aside(folder)
    except OSError as error:
        raise IdentityStateFailed(
            f"Couldn't remove {identity}'s run conversations in {folder}: {word_error(error)}"
        ) from None


def find_conversations_dir(state_dir: Path | str, workspace_id: str) -> Path | None:
    if not is_path_segment(workspace_id):
        return None
    identity_root = find_identity_root(str(state_dir), AGENT_IDENTITY)
    return Path(find_workspace_conversations(identity_root, workspace_id))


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
    _copy_form(own_home / seed.source, target, seed)


def _copy_form(source: Path, target: Path, seed: StateSeed) -> None:
    match seed.form:
        case "file":
            with replacing(target, PRIVATE_FILE) as copy:
                shutil.copyfile(source, copy)
        case "sqlite":
            _copy_database(source, target, seed.left_out_tables)
        case _:
            assert_never(seed.form)


def _copy_database(source: Path, target: Path, left_out_tables: tuple[str, ...]) -> None:
    for ending in WAL_FILE_ENDINGS:
        with replacing(target.with_name(target.name + ending), PRIVATE_FILE):
            pass
    with (
        closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as reading,
        replacing(target, PRIVATE_FILE) as temporary,
        closing(sqlite3.connect(temporary)) as copy,
    ):
        reading.backup(copy)
        _delete_rows(copy, left_out_tables)


def _delete_rows(database: sqlite3.Connection, tables: tuple[str, ...]) -> None:
    present = {
        name for (name,) in database.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    for table in (table for table in tables if table in present):
        database.execute(f'DELETE FROM "{table}"')
    database.commit()
    database.execute("VACUUM")
    ((journal_mode,),) = database.execute("PRAGMA journal_mode").fetchall()
    if journal_mode == "wal":
        database.execute("PRAGMA wal_checkpoint(TRUNCATE)")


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
