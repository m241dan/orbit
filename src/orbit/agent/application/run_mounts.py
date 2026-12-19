"""A run's mounts made real while habitats are enabled: the checkouts of the workspace's mirror
they name, made for the run or the coder's own, each bound at its own path, with the mirror bound
read-only beside them, as their alternates need it, or for a run with none an empty workroom made
among the checkouts, under a root the runner binds from, bound writable at ``/work``; and the
uploads folder, made if it's missing, bound read-only while it's a real directory in the
workspace; a paired task's contract's files, written once per version, bound read-only; the
run's own checkouts and workroom dropped once it ends, however it ends."""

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
    TempDirs,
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
"""Why a run mounting a contract fails where no contracts are written."""


async def _write_no_contract(contract: Contract) -> str:
    """Refuse to write ``contract``'s files: nothing writes them here."""
    raise ContractFilesFailed(NO_CONTRACTS)


@dataclass(frozen=True)
class RunPlace:
    """Where a run works: in ``root`` on the host, and in ``workdir`` in its container, which
    mounts ``binds``; ``uploads`` is where the run reads the uploads folder, if it mounts it."""

    root: str
    workdir: str
    binds: tuple[BindMount, ...]
    uploads: str | None = None


@dataclass(frozen=True)
class MountSite:
    """What a run's mounts are made with: the coder's ``tree``, readied for the coder's
    checkout, and ``publish``, which tells of a run's checkout or workroom that couldn't be
    dropped."""

    tree: CoderTree
    publish: Publish


class RunMounts:
    """Makes the mounts of runs in the workspace ``workspace_id``: its checkouts made by
    ``checkouts`` from its mirror at ``mirror``, its uploads folder where ``uploads`` makes
    it, made if it's missing, as each run that mounts it starts, and a paired task's contract's
    files where ``contracts`` writes them; without it, a run mounting a contract fails.

    Each run's own checkout is named for its kind and numbered, ``snapshot-3``, and the workroom
    of a run with none ``workroom-3``, from the count of one :class:`NumberedCheckouts`, one
    left under that name by an earlier orbit dropped first.
    """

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
        """The place a run with ``mounts`` works, made with ``site``: in its checkout, the
        coder's readied as :meth:`CoderTree.prepare` does with ``keep``, or a run's own made at
        its commit and dropped on the way out; without one, in a new empty workroom made among
        the workspace's checkouts, so under a root the runner binds from, bound writable at the
        container's workdir and dropped on the way out. Its workdir
        and binds are as :func:`place_mounts` says, and the place names where the run reads the
        uploads folder, made first if it's missing, so that one a later upload stores into is the
        one bound; when it's a symlink or lies through one, it isn't bound at all. A contract
        mount's files are written first, if no earlier run wrote them. Runtime state is bound by
        whatever knows the runtime.

        Making a checkout or a workroom raises :class:`TreeFailed` as the tree or the checkouts
        do, and writing a contract's files :class:`ContractFilesFailed`. A failure to drop a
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
            # A run on the host reads the uploads where they're stored; one in a container reads
            # them at the bind's target, UPLOADS_TARGET, as the planner words its prompt.
            root = checkouts[0] if workroom is None else workroom
            yield RunPlace(root, place.workdir, place.binds, uploads)

    async def _enter_checkouts(
        self, stack: AsyncExitStack, mounts: Sequence[Mount], site: MountSite, keep: bool
    ) -> tuple[str, ...]:
        """The paths of the checkouts ``mounts`` name, in order, each entered on ``stack`` as
        :meth:`_enter` makes it with ``site`` and ``keep``."""
        return tuple(
            [
                await stack.enter_async_context(self._enter(mount, site, keep))
                for mount in mounts
                if isinstance(mount, CheckoutMount)
            ]
        )

    async def _make_uploads_for(self, mounts: Sequence[Mount]) -> str | None:
        """The uploads folder, made if it's missing, when ``mounts`` mount it and it's a real
        directory in the workspace."""
        wanted = any(isinstance(mount, UploadsMount) for mount in mounts)
        return await self._make_uploads() if wanted else None

    async def write_contract(self, contract: Contract) -> str:
        """Write ``contract``'s files for the runs that mount it, unless an earlier write did;
        returns their directory. Raises :class:`ContractFilesFailed` when they can't be
        written."""
        return await self._write_contract(contract)

    async def _write_contract_for(self, mounts: Sequence[Mount]) -> str | None:
        """The directory of the contract's files ``mounts`` mount, written if no earlier run
        wrote them; none when they mount none."""
        contract = next((mount for mount in mounts if isinstance(mount, ContractMount)), None)
        return None if contract is None else await self._write_contract(contract.contract)

    @asynccontextmanager
    async def _enter(self, mount: CheckoutMount, site: MountSite, keep: bool) -> AsyncIterator[str]:
        """The path of ``mount``'s checkout: the coder's, readied by ``site``'s tree with
        ``keep``; or a run's own, made now and dropped on the way out, the drop waited out
        however often this is cancelled meanwhile, publishing with ``site`` why it couldn't
        be."""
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
        """The path of a run's new empty workroom among the checkouts, numbered as its
        checkouts are, dropped on the way out as :meth:`_enter` drops a checkout, publishing
        with ``publish`` why it couldn't be."""
        name = self._names.number(WORKROOM)
        path = await self._checkouts.make_workroom(self.workspace_id, name)
        try:
            yield path
        finally:
            await waited_out(self._drop(path, publish))

    async def _make(self, mount: CheckoutMount) -> str:
        """A fresh checkout for ``mount``, at its commit, named for its target and numbered, one
        left by an earlier orbit under its name dropped first."""
        name = self._names.number(mount.target)
        return await make_fresh_checkout(self._checkouts, mount.workspace_id, mount.commit, name)

    async def _drop(self, path: str, publish: Publish) -> None:
        """Drop the run's checkout or workroom at ``path``, publishing why with ``publish`` if
        it can't be."""
        try:
            await self._checkouts.drop(path)
        except TreeFailed as exc:
            message = f"The checkout at {path} couldn't be dropped and is left over: {exc}"
            await publish(ErrorOccurred(code=GIT_FAILED, message=message))


@asynccontextmanager
async def enter_temp_dir(temp_dirs: TempDirs) -> AsyncIterator[str]:
    """A new empty directory from ``temp_dirs``, removed on the way out, however the body
    ends."""
    path = await temp_dirs.make()
    try:
        yield path
    finally:
        await temp_dirs.remove(path)
