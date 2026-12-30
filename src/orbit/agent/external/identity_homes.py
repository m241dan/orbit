import asyncio
import fcntl
import os
import shutil
import sqlite3
import threading
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import assert_never

from orbit.agent.application.ports import IdentityStateFailed
from orbit.agent.domain.mounts import (
    AGENT_IDENTITY,
    RunHolding,
    RunKey,
    StateLayout,
    StateSeed,
    choose_dead_orbits,
    find_conversation_root,
    find_identity_root,
    find_run_conversation_root,
    find_run_conversations,
    find_run_folder,
    find_run_hold,
    find_run_holds,
    find_runs,
    find_state_layout,
    find_workspace_conversations,
    is_reclaimable_orbit,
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


@dataclass(frozen=True)
class _RunHold:
    descriptor: int
    runs: frozenset[RunKey]


class _RunHolds:
    """Each orbit's runs' folders held by this process, by a lock on the orbit's file under
    ``run-holds/``, from the first of its runs prepared until the last is removed or the process
    ends, however it ends; one for the whole process, as a lock is held by the process, whichever
    :class:`IdentityHomes` takes it."""

    def __init__(self) -> None:
        self._holds: dict[Path, _RunHold] = {}
        self._holding = threading.Lock()

    def hold(self, identity: str, path: Path, base: Path, run: RunKey) -> None:
        with self._holding:
            hold = self._holds.get(path) or _RunHold(_take_hold(identity, path, base), frozenset())
            self._holds[path] = replace(hold, runs=hold.runs | {run})

    def release(self, path: Path, run: RunKey) -> None:
        with self._holding:
            hold = self._holds.pop(path, None)
            if hold is None:
                return
            runs = hold.runs - {run}
            if runs:
                self._holds[path] = replace(hold, runs=runs)
            else:
                os.close(hold.descriptor)


_RUN_HOLDS = _RunHolds()


def _take_hold(identity: str, path: Path, base: Path) -> int:
    try:
        _make_private_directories(base, path.parent)
        descriptor = _lock_hold(path, fcntl.LOCK_EX)
    except OSError as error:
        raise IdentityStateFailed(
            f"Couldn't hold {identity}'s run conversations by {path}: {word_error(error)}"
        ) from None
    assert descriptor is not None
    return descriptor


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
        hold = Path(find_run_hold(identity_root, run.orbit_id))
        _RUN_HOLDS.hold(identity, hold, self._state_dir, run)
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
        await asyncio.to_thread(self._remove_run_conversation, identity, run)

    def _remove_run_conversation(self, identity: str, run: RunKey) -> None:
        identity_root = find_identity_root(str(self._state_dir), identity)
        _remove_folder(identity, Path(find_run_folder(identity_root, run)))
        _RUN_HOLDS.release(Path(find_run_hold(identity_root, run.orbit_id)), run)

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

    async def remove_dead_run_conversations(self, identity: str) -> None:
        """Remove every chat's runs' folders that no process holds, as :func:`remove_moved_aside`
        does, with their hold files, holding each while it's removed. Raises
        :class:`IdentityStateFailed` when they can't be read or removed."""
        await asyncio.to_thread(self._remove_dead_run_conversations, identity)

    def _remove_dead_run_conversations(self, identity: str) -> None:
        identity_root = find_identity_root(str(self._state_dir), identity)
        holds = Path(find_run_holds(identity_root))
        try:
            orbit_ids = _list_reclaimable(Path(find_runs(identity_root)), holds)
            if orbit_ids:
                _make_private_directories(self._state_dir, holds)
            with _try_holds(holds, orbit_ids) as holdings:
                for orbit_id in choose_dead_orbits(holdings):
                    remove_moved_aside(Path(find_run_conversations(identity_root, orbit_id)))
                    (holds / orbit_id).unlink(missing_ok=True)
        except OSError as error:
            raise IdentityStateFailed(
                f"Couldn't remove {identity}'s dead run conversations in {identity_root}:"
                f" {word_error(error)}"
            ) from None


def _list_reclaimable(*directories: Path) -> frozenset[str]:
    return frozenset(
        name
        for directory in directories
        if directory.is_dir()
        for name in os.listdir(directory)
        if is_reclaimable_orbit(name)
    )


@contextmanager
def _try_holds(holds: Path, orbit_ids: Iterable[str]) -> Iterator[Mapping[str, RunHolding]]:
    descriptors: dict[str, int | None] = {}
    try:
        for orbit_id in orbit_ids:
            descriptors[orbit_id] = _lock_hold(holds / orbit_id, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield _read_holdings(descriptors)
    finally:
        _close_holds(descriptors.values())


def _read_holdings(descriptors: Mapping[str, int | None]) -> Mapping[str, RunHolding]:
    return {
        orbit_id: "held" if descriptor is None else "free"
        for orbit_id, descriptor in descriptors.items()
    }


def _close_holds(descriptors: Iterable[int | None]) -> None:
    for descriptor in descriptors:
        if descriptor is not None:
            os.close(descriptor)


def _lock_hold(path: Path, operation: int) -> int | None:
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, PRIVATE_FILE)
    try:
        fcntl.flock(descriptor, operation)
    except BlockingIOError:
        os.close(descriptor)
        return None
    except OSError:
        os.close(descriptor)
        raise
    if _is_same_file(descriptor, path):
        return descriptor
    os.close(descriptor)
    return _lock_hold(path, operation)


def _is_same_file(descriptor: int, path: Path) -> bool:
    try:
        named = path.stat()
    except FileNotFoundError:
        return False
    held = os.fstat(descriptor)
    return (named.st_dev, named.st_ino) == (held.st_dev, held.st_ino)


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
