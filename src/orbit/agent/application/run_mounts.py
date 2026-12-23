from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.fresh_checkouts import make_fresh_checkout
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    ContractFilesFailed,
    MakeUploads,
    Publish,
    TreeFailed,
    WriteContract,
)
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import (
    CODER,
    WORKROOM,
    CheckoutMount,
    ContractMount,
    Mount,
    MountPaths,
    UploadsMount,
    place_mounts,
)
from orbit.agent.domain.pairs import Contract
from orbit.execution.cancelling import waited_out
from orbit.protocol import GIT_FAILED, ErrorOccurred

NO_CONTRACTS = "This workspace can't write a pair's contract for its run."


async def _write_no_contract(contract: Contract) -> str:
    raise ContractFilesFailed(NO_CONTRACTS)


@dataclass(frozen=True)
class RunPlace:
    root: str
    workdir: str
    binds: tuple[BindMount, ...]
    uploads: str | None = None


@dataclass(frozen=True)
class MountSite:
    tree: CoderTree
    publish: Publish


class RunMounts:
    """Without ``contracts``, a run mounting a contract fails."""

    def __init__(
        self,
        workspace_id: str,
        checkouts: Checkouts,
        mirror: str,
        uploads: MakeUploads,
        contracts: WriteContract = _write_no_contract,
    ) -> None:
        self.workspace_id = workspace_id
        self._checkouts = checkouts
        self._mirror = mirror
        self._make_uploads = uploads
        self._write_contract = contracts
        self._names = NumberedCheckouts(checkouts, workspace_id)

    @asynccontextmanager
    async def materialize(
        self, mounts: Sequence[Mount], site: MountSite, keep: bool
    ) -> AsyncIterator[RunPlace]:
        """The place a run with ``mounts`` works, made with ``site``; a run's own checkout or
        workroom is dropped on the way out.

        Raises :class:`TreeFailed` when a checkout or a workroom can't be made, and
        :class:`ContractFilesFailed` when a contract's files can't be written. A failure to drop a
        run's checkout or workroom is published rather than raised, so the run's result, or its
        exception, stands.
        """
        async with AsyncExitStack() as stack:
            checkouts = await self._enter_checkouts(stack, mounts, site, keep)
            uploads = await self._make_uploads_for(mounts)
            workroom = (
                None
                if checkouts
                else await stack.enter_async_context(self._enter_workroom(site.publish))
            )
            contract = await self._write_contract_for(mounts)
            paths = MountPaths(checkouts, self._mirror, uploads, workroom, contract)
            place = place_mounts(mounts, paths)
            root = checkouts[0] if workroom is None else workroom
            yield RunPlace(root, place.workdir, place.binds, uploads)

    async def _enter_checkouts(
        self, stack: AsyncExitStack, mounts: Sequence[Mount], site: MountSite, keep: bool
    ) -> tuple[str, ...]:
        return tuple(
            [
                await stack.enter_async_context(self._enter(mount, site, keep))
                for mount in mounts
                if isinstance(mount, CheckoutMount)
            ]
        )

    async def _make_uploads_for(self, mounts: Sequence[Mount]) -> str | None:
        wanted = any(isinstance(mount, UploadsMount) for mount in mounts)
        return await self._make_uploads() if wanted else None

    async def write_contract(self, contract: Contract) -> str:
        """Write ``contract``'s files for the runs that mount it, unless an earlier write did;
        returns their directory. Raises :class:`ContractFilesFailed` when they can't be written."""
        return await self._write_contract(contract)

    async def _write_contract_for(self, mounts: Sequence[Mount]) -> str | None:
        contract = next((mount for mount in mounts if isinstance(mount, ContractMount)), None)
        return None if contract is None else await self._write_contract(contract.contract)

    @asynccontextmanager
    async def _enter(self, mount: CheckoutMount, site: MountSite, keep: bool) -> AsyncIterator[str]:
        if mount.target == CODER:
            yield await site.tree.prepare(keep)
            return
        path = await self._make(mount)
        try:
            yield path
        finally:
            await waited_out(self._drop(path, site.publish))

    @asynccontextmanager
    async def _enter_workroom(self, publish: Publish) -> AsyncIterator[str]:
        name = self._names.number(WORKROOM)
        path = await self._checkouts.make_workroom(self.workspace_id, name)
        try:
            yield path
        finally:
            await waited_out(self._drop(path, publish))

    async def _make(self, mount: CheckoutMount) -> str:
        name = self._names.number(mount.target)
        return await make_fresh_checkout(self._checkouts, mount.workspace_id, mount.commit, name)

    async def _drop(self, path: str, publish: Publish) -> None:
        try:
            await self._checkouts.drop(path)
        except TreeFailed as exc:
            message = f"The checkout at {path} couldn't be dropped and is left over: {exc}"
            await publish(ErrorOccurred(code=GIT_FAILED, message=message))
