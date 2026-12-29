import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import PurePath

from orbit.agent.application.browsing import Browsing
from orbit.agent.application.check_slots import CheckSlots
from orbit.agent.application.clones import Clones
from orbit.agent.application.coder_slots import CoderSlots
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.failures import log_unexpected
from orbit.agent.application.purge import purge
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.application.workspace_source import WorkspaceSource, WorkspaceUnavailable
from orbit.agent.domain.clones import added_url, local_clone_source
from orbit.agent.domain.purging import Purged, PurgeLosses, word_owned_refusal
from orbit.agent.domain.refusals import STOPPING, Refused, failed_to
from orbit.agent.domain.workspaces import (
    RegisteredWorkspace,
    check_addable,
    check_directory,
    check_removable,
    served_workspace,
)
from orbit.protocol import INVALID, AddWorkspace, RemoveWorkspace


class _ServedPurging:
    def __init__(
        self, host: WorkspaceHost, workspaces: WorkspaceSource, stop: Callable[[], Awaitable[None]]
    ) -> None:
        self._host = host
        self._workspaces = workspaces
        self._stop = stop
        self._name = host.display_name

    async def find(self, key: str) -> RegisteredWorkspace:
        return RegisteredWorkspace(key, self._name, served=True, managed=self._host.managed)

    @asynccontextmanager
    async def held(self, workspace: RegisteredWorkspace) -> AsyncIterator[str | None]:
        owner = self._host.owner
        yield None if owner is None else word_owned_refusal(self._name, owner)

    async def losses(self, workspace: RegisteredWorkspace) -> PurgeLosses:
        try:
            return await self._workspaces.losses(workspace.id)
        except WorkspaceUnavailable as exc:
            raise Refused(exc.code, f"Can't purge {self._name}: {exc}") from None

    async def stop(self, workspace: RegisteredWorkspace) -> None:
        await self._stop()

    async def delete(self, workspace: RegisteredWorkspace) -> Purged:
        try:
            return await self._workspaces.purge(workspace.id)
        except WorkspaceUnavailable as exc:
            unpurged = f"Removed {self._name}, but couldn't purge it: {exc}"
            finish = f"run orbit db forget {self._name} to finish."
            raise Refused(exc.code, f"{unpurged}; {finish}") from None


async def _flag_anyway(host: WorkspaceHost, workspaces: WorkspaceSource, *, served: bool) -> None:
    try:
        if served:
            await workspaces.restore_served(host.workspace_id)
        else:
            await workspaces.set_served(host.workspace_id, False)
    except WorkspaceUnavailable as exc:
        flag = "served" if served else "not served"
        log_unexpected(failed_to(f"flag {host.display_name} {flag}", exc), exc)


@dataclass(frozen=True)
class ServedParts:
    hosts: dict[str, WorkspaceHost]
    workspaces: WorkspaceSource
    changing: asyncio.Lock
    closing: Callable[[], bool]
    coders: CoderSlots
    checks: CheckSlots
    containers: ContainerMemory
    drop_background_tests: Callable[[str], Awaitable[None]]
    clones: Clones
    browsing: Browsing | None
    serve: Callable[[WorkspaceHost], None]
    begin: Callable[[WorkspaceHost], Awaitable[None]]
    detach: Callable[[SessionConnection], None]
    changed: Callable[[SessionConnection | None], Awaitable[None]]
    reread_totals: Callable[[], None]


class ServedSet:
    """Makes one change at a time, as each changes what's served across its awaits. An
    ``AddWorkspace`` with a URL is accepted at once, the repository cloned in the background and
    then added as a managed workspace."""

    def __init__(self, parts: ServedParts) -> None:
        self._parts = parts
        self._hosts = parts.hosts
        self._workspaces = parts.workspaces

    async def change(
        self, command: AddWorkspace | RemoveWorkspace, connection: SessionConnection
    ) -> None:
        """Add or remove the workspace ``command`` names once no other change is under way, or start
        cloning the repository it names. Raises :class:`Refused` when the change can't be made, as
        once closing or for a path outside the browsable root."""
        if isinstance(command, RemoveWorkspace):
            async with self._locked():
                await self._remove(command, connection)
            return
        url = added_url(command.path, command.url)
        if url is not None:
            await self._confine_source(url)
            self._clone(url)
            return
        assert command.path is not None
        async with self._locked():
            await self._add(command.path, connection)

    async def _confine(self, path: str, managed: bool) -> None:
        if not managed and self._parts.browsing is not None:
            await self._parts.browsing.confined(path)

    async def _confine_source(self, url: str) -> None:
        path = local_clone_source(url)
        if path is not None and self._parts.browsing is not None:
            await self._parts.browsing.confined(path)

    @asynccontextmanager
    async def _locked(self) -> AsyncIterator[None]:
        async with self._parts.changing:
            self._check_open()
            yield

    def _check_open(self) -> None:
        if self._parts.closing():
            raise Refused(INVALID, STOPPING)

    def _clone(self, url: str) -> None:
        self._check_open()

        async def serve(path: str) -> str:
            async with self._locked():
                return await self._add(path, None, managed=True)

        self._parts.clones.start(url, self._workspaces, serve)

    async def _add(
        self, path: str, connection: SessionConnection | None, managed: bool = False
    ) -> str:
        workspaces = self._workspaces
        check_addable(path, absolute=PurePath(path).is_absolute())
        await self._confine(path, managed)
        check_directory(path, await workspaces.kind(path))
        root = await workspaces.top_level(path)
        await self._confine(root, managed)
        served = self._served_at(root)
        if served is not None:
            return served
        try:
            host = await workspaces.open(root, managed=managed)
        except WorkspaceUnavailable as exc:
            raise Refused(exc.code, f"Can't add {root}: {exc}") from None
        try:
            await self._start(host, connection)
        except BaseException:
            try:
                await _flag_anyway(host, workspaces, served=False)
            finally:
                await self._let_go(host)
            raise
        return host.workspace_id

    def _served_at(self, root: str) -> str | None:
        return next((host.workspace_id for host in self._hosts.values() if host.path == root), None)

    async def _start(self, host: WorkspaceHost, connection: SessionConnection | None) -> None:
        self._parts.serve(host)
        await self._parts.begin(host)
        await self._parts.changed(connection)

    async def _remove(self, command: RemoveWorkspace, connection: SessionConnection) -> None:
        host = self._hosts[served_workspace(command.workspace, tuple(self._hosts))]
        self._check_removable(host)
        try:
            async with AsyncExitStack() as stack:
                stop = partial(self._stop, host, connection, stack)
                if command.purge:
                    await purge(_ServedPurging(host, self._workspaces, stop), host.workspace_id)
                else:
                    await stop()
        finally:
            if command.purge:
                self._parts.reread_totals()

    async def _stop(
        self, host: WorkspaceHost, connection: SessionConnection, stack: AsyncExitStack
    ) -> None:
        await self._unflag(host)
        stack.push_async_callback(self._parts.changed, connection)
        stack.push_async_callback(self._workspaces.close, host.workspace_id)
        if connection.workspace == host.workspace_id:
            self._parts.detach(connection)
        await self._close_host(host)

    @staticmethod
    def _check_removable(host: WorkspaceHost) -> None:
        viewed = host.connections.others_view()
        check_removable(host.display_name, host.activity, viewed)

    async def _unflag(self, host: WorkspaceHost) -> None:
        try:
            await self._workspaces.set_served(host.workspace_id, False)
        except WorkspaceUnavailable as exc:
            raise Refused(
                exc.code, f"Can't remove {host.display_name}, which is still served: {exc}"
            ) from None
        try:
            self._check_removable(host)
        except Refused:
            await _flag_anyway(host, self._workspaces, served=True)
            raise

    async def _let_go(self, host: WorkspaceHost) -> None:
        try:
            await self._close_host(host)
        finally:
            await self._workspaces.close(host.workspace_id)

    async def _close_host(self, host: WorkspaceHost) -> None:
        self._hosts.pop(host.workspace_id, None)
        self._parts.coders.drop(host.workspace_id)
        self._parts.checks.drop(host.workspace_id)
        self._parts.containers.drop(host.workspace_id)
        try:
            await self._parts.drop_background_tests(host.workspace_id)
        finally:
            await host.close()
