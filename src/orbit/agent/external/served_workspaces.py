import asyncio
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from orbit.agent.application.failures import log_unexpected
from orbit.agent.application.ports import Cloner, HabitatRuntime
from orbit.agent.application.recovery import RecoveryFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.application.workspace_source import NotARepository, WorkspaceUnavailable
from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.config import OrbitConfig
from orbit.agent.domain.config_errors import INVALID_CONFIG, ConfigError
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.purging import Purged, PurgeLosses, PurgeRefused
from orbit.agent.domain.refusals import failed_to
from orbit.agent.domain.workspaces import PathKind, word_no_work_tree
from orbit.agent.external.batch_paths import read_path_facts
from orbit.agent.external.config_file import read_config
from orbit.agent.external.git import GitUnavailable
from orbit.agent.external.repository import (
    RepositoryUnreadable,
    find_git_place,
    git_top_level,
    has_git_identity,
    in_git_work_tree,
    orbit_dir,
)
from orbit.agent.external.session_import import ImportBlocked
from orbit.agent.external.sqlite_schema import StoreError
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.store_startup import OpenedStore, open_workspace_store
from orbit.agent.external.workspace_lock import WorkspaceLock
from orbit.agent.external.workspace_purge import purge_losses, purge_workspace
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.execution.cancelling import shielded
from orbit.protocol import INTERNAL, INVALID, WorkspaceCloning
from orbit.wording import word_os_error


@dataclass(frozen=True)
class ServedWorkspace:
    root: Path
    owner: WorkspaceOwner | None
    lock: WorkspaceLock
    kept: bool = False

    def let_go(self) -> None:
        if not self.kept:
            self.lock.close()


@dataclass(frozen=True)
class Restored:
    served: tuple[tuple[ServedWorkspace, Callable[[], WorkspaceHost]], ...]
    warnings: tuple[str, ...]


type HostMaker = Callable[[ServedWorkspace, OrbitConfig], Callable[[OpenedStore], WorkspaceHost]]

type _Prepared = tuple[ServedWorkspace, Callable[[OpenedStore], WorkspaceHost]]


@dataclass(frozen=True)
class OpenedWorkspace:
    served: ServedWorkspace
    workspace_id: str
    make: Callable[[], WorkspaceHost]


@dataclass(frozen=True)
class Configuring:
    config_dir: Path
    worktree: bool
    runtime: str | None = None


@dataclass(frozen=True)
class Opening:
    configuring: Configuring
    flag: bool
    url: str | None = None
    managed: bool = False
    held: WorkspaceLock | None = None


async def open_workspace(
    store: SqliteStore, root: Path, make_host: HostMaker, opening: Opening
) -> OpenedWorkspace:
    """Raises :class:`WorkspaceUnavailable`, as :class:`NotARepository` outside a git
    repository, if the workspace can't be opened, having let its lock go. Cancelled while it's
    prepared, it lets the lock go before the cancellation ends."""
    preparing = asyncio.ensure_future(asyncio.to_thread(_prepare, root, make_host, opening))
    try:
        served, make = await shielded(preparing)
    except asyncio.CancelledError:
        _let_go_prepared(preparing)
        raise
    try:
        opened = await _open_view(store, root, owned=served.owner is None, opening=opening)
    except BaseException:
        served.let_go()
        raise
    return OpenedWorkspace(served, opened.store.workspace_id, lambda: make(opened))


def _prepare(root: Path, make_host: HostMaker, opening: Opening) -> _Prepared:
    _check_repository(root)
    served = _locked_served(root, opening)
    try:
        return served, make_host(served, workspace_config(root, opening.configuring))
    except BaseException:
        served.let_go()
        raise


def _check_repository(root: Path) -> None:
    try:
        place = find_git_place(str(root))
    except GitUnavailable as exc:
        raise WorkspaceUnavailable(
            f"Can't tell whether {root} is a git repository: {exc}", INTERNAL
        ) from None
    if place == "git-directory":
        raise WorkspaceUnavailable(word_no_work_tree(str(root)), INVALID)
    if place == "outside":
        _orbit_dir(root)
        raise NotARepository(str(root))


def _locked_served(root: Path, opening: Opening) -> ServedWorkspace:
    if opening.held is not None:
        return ServedWorkspace(root, None, opening.held, kept=True)
    lock, owner = locked(root, opening.url)
    return ServedWorkspace(root, owner, lock)


class ServedWorkspaces:
    """The workspaces served from ``store``, each with its host made by ``make_host``
    and configured as ``configuring`` says, added by path or as clones ``cloner`` makes, and
    purged from the habitat ``runtime`` too. Each holds its workspace lock until it's removed or
    :meth:`let_go`, and one added again at a root whose lock is still held keeps that lock."""

    def __init__(
        self,
        store: SqliteStore,
        make_host: HostMaker,
        cloner: Cloner,
        *,
        configuring: Configuring,
        runtime: HabitatRuntime | None = None,
    ) -> None:
        self._store = store
        self._runtime = runtime
        self._make_host = make_host
        self._cloner = cloner
        self._configuring = configuring
        self._locks: dict[str, WorkspaceLock] = {}
        self._roots: dict[str, Path] = {}
        self._fresh: list[str] = []
        self.url: str | None = None

    @property
    def locks(self) -> tuple[WorkspaceLock, ...]:
        return tuple(self._locks.values())

    def served(
        self, root: Path, *, managed: bool = False
    ) -> tuple[ServedWorkspace, Callable[[], WorkspaceHost]]:
        """Leave the workspace flagged as it was until :meth:`flag_served`.
        Raises :class:`WorkspaceUnavailable` if it can't be served."""
        opening = Opening(self._configuring, flag=False, managed=managed)
        return asyncio.run(self._open_and_hold(root, opening))

    def cloned(self, url: str) -> str:
        """Make a clone that :meth:`drop_clones` removes unless
        :meth:`keep_clones` is called first. Raises :class:`CloneFailed` if it fails."""
        path = asyncio.run(self.clone(url, _ignore_progress))
        self._fresh.append(path)
        return path

    def keep_clones(self) -> None:
        self._fresh.clear()

    def drop_clones(self) -> None:
        """Remove the clones that aren't kept, their locks let go first."""
        for path in self._fresh:
            asyncio.run(self.remove(path))
        self._fresh.clear()

    def flag_served(self) -> None:
        """Raises :class:`WorkspaceUnavailable` if the store fails, having
        flagged those it flagged not served again."""
        asyncio.run(self._flag_served())

    async def _flag_served(self) -> None:
        flagged: list[str] = []
        try:
            for workspace_id in tuple(self._locks):
                await self.set_served(workspace_id, True)
                flagged.append(workspace_id)
        except WorkspaceUnavailable:
            for workspace_id in flagged:
                await self._unflag_anyway(workspace_id, self._roots[workspace_id])
            raise

    async def _unflag_anyway(self, workspace_id: str, root: Path) -> None:
        await _unflag_anyway(WorkspaceRegistry(self._store), workspace_id, root)

    def flag_and_restore(self) -> Restored:
        """Raises :class:`WorkspaceUnavailable` as
        :meth:`read_flagged` says, leaving every flag as it was, or as :meth:`flag_served` says."""
        flagged = self.read_flagged()
        self.flag_served()
        return self.restore(flagged)

    def read_flagged(self) -> list[tuple[str, Path]]:
        """Raises :class:`WorkspaceUnavailable` as ``INTERNAL`` if the
        store fails."""
        with _raise_as_unavailable(StoreError):
            flagged = asyncio.run(WorkspaceRegistry(self._store).served())
        return [(workspace_id, Path(path)) for workspace_id, path in flagged]

    def restore(self, flagged: Sequence[tuple[str, Path]]) -> Restored:
        return _collect_restored(
            [
                self._serve_again(root)
                for workspace_id, root in flagged
                if not self.serves(workspace_id)
            ]
        )

    def _serve_again(self, root: Path) -> tuple[ServedWorkspace, Callable[[], WorkspaceHost]] | str:
        if not root.is_dir():
            return f"The workspace {root} is gone, so it isn't served."
        try:
            return self.served(root)
        except NotARepository as exc:
            return (
                f"The workspace {root} isn't served: {exc} Or run orbit db forget {root} to drop"
                " its records."
            )
        except WorkspaceUnavailable as exc:
            return f"The workspace {root} isn't served: {exc}"

    def serves(self, workspace_id: str) -> bool:
        return workspace_id in self._locks

    async def kind(self, path: str) -> PathKind:
        return await asyncio.to_thread(_kind, Path(path))

    async def top_level(self, path: str) -> str:
        return str(await asyncio.to_thread(top_level, Path(path).resolve()))

    async def read_path_facts(self, path: str) -> PathFacts:
        return await asyncio.to_thread(read_path_facts, path)

    async def clone(self, url: str, progress: Callable[[WorkspaceCloning], None]) -> str:
        return await self._cloner.clone(url, progress)

    async def remove(self, path: str) -> None:
        await self._cloner.remove(path)

    async def open(self, root: str, *, managed: bool = False) -> WorkspaceHost:
        opening = Opening(self._configuring, flag=True, managed=managed)
        _, make = await self._open_and_hold(Path(root), opening)
        return make()

    async def _open_and_hold(
        self, root: Path, opening: Opening
    ) -> tuple[ServedWorkspace, Callable[[], WorkspaceHost]]:
        opening = replace(opening, url=self.url, held=self._find_held_lock(root))
        opened = await open_workspace(self._store, root, self._make_host, opening)
        if self.url is not None and self.url != opening.url:
            await self._name_url(opened, self.url, flagged=opening.flag)
        self._locks[opened.workspace_id] = opened.served.lock
        self._roots[opened.workspace_id] = root
        return opened.served, opened.make

    def _find_held_lock(self, root: Path) -> WorkspaceLock | None:
        return next(
            (
                lock
                for workspace_id, lock in self._locks.items()
                if lock.held and self._roots[workspace_id] == root
            ),
            None,
        )

    async def _name_url(self, opened: OpenedWorkspace, url: str, *, flagged: bool) -> None:
        """Raises :class:`WorkspaceUnavailable` as ``INTERNAL`` if the lock
        can't name ``url``, having let it go and flagged the workspace not served again if it was
        ``flagged``."""
        lock = opened.served.lock
        try:
            lock.announce(url)
        except OSError as exc:
            opened.served.let_go()
            if flagged:
                await self._unflag_anyway(opened.workspace_id, opened.served.root)
            raise WorkspaceUnavailable(
                f"Couldn't write the workspace lock {lock.path}: {word_os_error(exc)}", INTERNAL
            ) from None

    async def set_served(self, workspace_id: str, served: bool) -> None:
        with _raise_as_unavailable(StoreError):
            await WorkspaceRegistry(self._store).set_served(workspace_id, served)

    async def restore_served(self, workspace_id: str) -> None:
        with _raise_as_unavailable(StoreError):
            await WorkspaceRegistry(self._store).restore_served(workspace_id)

    async def latest_added(self) -> str | None:
        with _raise_as_unavailable(StoreError):
            return await WorkspaceRegistry(self._store).latest_added()

    async def close(self, workspace_id: str) -> None:
        """Let go of the workspace's lock, leaving its flag as it is."""
        self._roots.pop(workspace_id)
        self._locks.pop(workspace_id).close()

    async def losses(self, workspace_id: str) -> PurgeLosses:
        with _raise_as_unavailable(StoreError):
            workspace = await WorkspaceRegistry(self._store).workspace(workspace_id)
        if workspace is None:
            return PurgeLosses()
        return await purge_losses(workspace, self._store.state_dir)

    async def purge(self, workspace_id: str) -> Purged:
        try:
            with _raise_as_unavailable(StoreError, OSError):
                return await purge_workspace(self._store, workspace_id, self._runtime)
        except PurgeRefused as exc:
            raise WorkspaceUnavailable(str(exc)) from None

    def let_go(self) -> None:
        for lock in self._locks.values():
            lock.close()
        self._locks.clear()
        self._roots.clear()


@contextmanager
def _raise_as_unavailable(*errors: type[Exception]) -> Iterator[None]:
    try:
        yield
    except errors as exc:
        raise WorkspaceUnavailable(str(exc), INTERNAL) from None


def _collect_restored(
    outcomes: Sequence[tuple[ServedWorkspace, Callable[[], WorkspaceHost]] | str],
) -> Restored:
    return Restored(
        tuple(outcome for outcome in outcomes if not isinstance(outcome, str)),
        tuple(outcome for outcome in outcomes if isinstance(outcome, str)),
    )


def _ignore_progress(progress: WorkspaceCloning) -> None: ...


def _let_go_prepared(preparing: asyncio.Future[_Prepared]) -> None:
    if preparing.cancelled() or preparing.exception() is not None:
        return
    served, _ = preparing.result()
    served.let_go()


def top_level(directory: Path) -> Path:
    top = git_top_level(str(directory))
    return Path(top) if top else directory


def _kind(path: Path) -> PathKind:
    if path.is_dir():
        return PathKind.DIRECTORY
    return PathKind.FILE if path.exists() else PathKind.MISSING


def workspace_config(root: Path, configuring: Configuring) -> OrbitConfig:
    """Raises :class:`WorkspaceUnavailable` if it or the user config is invalid,
    or, with a worktree, git has no identity for commits there."""
    problem = _identity_problem(root) if configuring.worktree else None
    if problem is not None:
        raise WorkspaceUnavailable(problem)
    try:
        return read_config(str(root), configuring.config_dir, configuring.runtime)
    except ConfigError as exc:
        raise WorkspaceUnavailable(f"{INVALID_CONFIG}{exc}") from None


def _identity_problem(root: Path) -> str | None:
    if not in_git_work_tree(str(root)) or has_git_identity(str(root)):
        return None
    return (
        f"Git has no identity for commits in {root}: set user.name and user.email"
        ' (git config --global user.name "…"), or mount your ~/.gitconfig into the container.'
    )


def locked(root: Path, url: str | None = None) -> tuple[WorkspaceLock, WorkspaceOwner | None]:
    """Raises :class:`WorkspaceUnavailable` as ``INTERNAL`` if the lock can't be found or
    made."""
    lock = WorkspaceLock(_orbit_dir(root))
    if url is not None:
        lock.announce(url)
    try:
        return lock, lock.take()
    except OSError as exc:
        raise WorkspaceUnavailable(
            f"Couldn't lock the repository with {lock.path}: {word_os_error(exc)}", INTERNAL
        ) from None


def _orbit_dir(root: Path) -> Path:
    try:
        return orbit_dir(str(root))
    except RepositoryUnreadable as exc:
        raise WorkspaceUnavailable(str(exc), INTERNAL) from None


async def _open_view(
    store: SqliteStore, root: Path, *, owned: bool, opening: Opening
) -> OpenedStore:
    with _raise_as_unavailable(StoreError, RepositoryUnreadable, ImportBlocked, RecoveryFailed):
        opened = await open_workspace_store(store, root, owned=owned)
        workspace_id = opened.store.workspace_id
        registry = WorkspaceRegistry(store)
        if opening.managed:
            await registry.set_managed(workspace_id)
        registered = await registry.workspace(workspace_id)
        if opening.flag:
            await _flag_served_or_undo(registry, workspace_id, root)
    return replace(opened, managed=registered is not None and registered.managed)


async def _flag_served_or_undo(registry: WorkspaceRegistry, workspace_id: str, root: Path) -> None:
    """Flag the workspace served; cancelled meanwhile, flag it not served again, which
    the store's in-order writes land after the flag."""
    try:
        await registry.set_served(workspace_id, True)
    except asyncio.CancelledError:
        await _unflag_anyway(registry, workspace_id, root)
        raise


async def _unflag_anyway(registry: WorkspaceRegistry, workspace_id: str, root: Path) -> None:
    """Flag the workspace not served again, only logging its own failure, as it
    cleans up after another one that it mustn't replace."""
    try:
        await registry.set_served(workspace_id, False)
    except StoreError as exc:
        log_unexpected(failed_to(f"flag {root} not served", exc), exc)
