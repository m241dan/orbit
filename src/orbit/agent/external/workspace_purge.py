import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from orbit.agent.application.ports import HabitatRuntime
from orbit.agent.application.purge import erase, purge
from orbit.agent.domain.purging import (
    Purged,
    PurgeLosses,
    PurgeRefused,
    word_locked_refusal,
    word_served_refusal,
)
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.agent.external.checkout_loss import find_checkout_loss
from orbit.agent.external.checkout_tree import NAME
from orbit.agent.external.clone_loss import clone_loss
from orbit.agent.external.fallback_files import remove_fallback_files
from orbit.agent.external.file_uploads import remove_uploads
from orbit.agent.external.git_checkouts import find_checkout_path, find_checkouts_dir
from orbit.agent.external.git_mirror import find_mirror_path
from orbit.agent.external.identity_homes import find_conversations_dir
from orbit.agent.external.moved_dirs import remove_moved_aside
from orbit.agent.external.repository import orbit_dir
from orbit.agent.external.run_file import running_server
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_lock import WorkspaceLock
from orbit.agent.external.workspace_registry import WorkspaceRegistry


async def purge_losses(workspace: RegisteredWorkspace, state_dir: Path) -> PurgeLosses:
    root = Path(workspace.path)
    cloned = tuple(await clone_loss(root)) if workspace.managed else ()
    checkout = find_checkout_path(state_dir, workspace.id, NAME)
    mirror = find_mirror_path(state_dir, workspace.id)
    if checkout is None or mirror is None:
        return PurgeLosses(clone=cloned)
    return PurgeLosses(cloned, tuple(await find_checkout_loss(checkout, root, mirror)))


class StorePurging:
    """Each part raises :class:`StoreError` if the store fails, and ``OSError`` if a file can't
    be deleted or a lock taken."""

    def __init__(self, store: SqliteStore, runtime: HabitatRuntime | None = None) -> None:
        self._store = store
        self._runtime = runtime

    async def find(self, key: str) -> RegisteredWorkspace | None:
        return await WorkspaceRegistry(self._store).find(key)

    @asynccontextmanager
    async def held(self, workspace: RegisteredWorkspace) -> AsyncIterator[str | None]:
        """Run the block holding the workspace lock of ``workspace``, if its directory is still
        there, giving why it can't be forgotten, if it can't."""
        server = running_server(self._store.state_dir) if workspace.served else None
        if server is not None:
            yield word_served_refusal(workspace.path, server.url)
        else:
            with _locked(Path(workspace.path)) as refusal:
                yield refusal

    async def losses(self, workspace: RegisteredWorkspace) -> PurgeLosses:
        return await purge_losses(workspace, self._store.state_dir)

    async def stop(self, workspace: RegisteredWorkspace) -> None: ...

    async def delete(self, workspace: RegisteredWorkspace) -> Purged:
        return await erase(self, workspace, self._runtime)

    async def remove_fallback_files(self, workspace: RegisteredWorkspace) -> int:
        repository = await asyncio.to_thread(orbit_dir, workspace.path)
        places = [self._store.state_dir, repository]
        return await asyncio.to_thread(remove_fallback_files, places, workspace.id)

    async def remove_session_locks(self, workspace_id: str) -> None:
        await self._store.remove_locks(workspace_id)

    async def remove_uploads(self, path: str) -> int:
        return await asyncio.to_thread(remove_uploads, Path(path))

    async def remove_clone(self, path: str) -> None:
        await asyncio.to_thread(remove_moved_aside, Path(path))

    async def remove_checkouts(self, workspace_id: str) -> None:
        checkouts = find_checkouts_dir(self._store.state_dir, workspace_id)
        if checkouts is not None:
            await asyncio.to_thread(remove_moved_aside, checkouts)

    async def remove_conversations(self, workspace_id: str) -> None:
        conversations = find_conversations_dir(self._store.state_dir, workspace_id)
        if conversations is not None:
            await asyncio.to_thread(remove_moved_aside, conversations)

    async def remove_mirror(self, workspace_id: str) -> None:
        mirror = find_mirror_path(self._store.state_dir, workspace_id)
        if mirror is not None:
            await asyncio.to_thread(remove_moved_aside, mirror)

    async def remove_records(self, workspace_id: str) -> int:
        return await WorkspaceRegistry(self._store).purge(workspace_id)


async def forget_workspace(
    store: SqliteStore, key: str, runtime: HabitatRuntime | None = None
) -> Purged:
    """Raises :class:`PurgeRefused`, deleting nothing, if no workspace is registered as ``key``,
    a running ``orbit serve`` serves it, another orbit holds its lock or deleting its clone or
    its checkouts would lose work; :class:`StoreError` if the store fails, and ``OSError`` if a
    file can't be deleted or the lock taken."""
    return await purge(StorePurging(store, runtime), key)


async def purge_workspace(
    store: SqliteStore, workspace_id: str, runtime: HabitatRuntime | None = None
) -> Purged:
    """Delete for a :func:`purge` that has held it and checked what it would lose. Raises
    :class:`PurgeRefused`, deleting nothing, if it isn't registered; :class:`StoreError` if the
    store fails, and ``OSError`` if a file can't be deleted, leaving it registered to be purged
    again."""
    workspace = await WorkspaceRegistry(store).workspace(workspace_id)
    if workspace is None:
        raise PurgeRefused(f"No workspace {workspace_id} is registered.")
    return await StorePurging(store, runtime).delete(workspace)


@contextmanager
def _locked(root: Path) -> Iterator[str | None]:
    if not root.is_dir():
        yield None
        return
    lock = WorkspaceLock(orbit_dir(str(root)))
    owner = lock.take()
    try:
        yield None if owner is None else word_locked_refusal(str(root), owner)
    finally:
        lock.close()
