from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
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
    SpecCopies,
    SpecCopyFailed,
    TreeFailed,
    WriteContract,
)
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.merge_holds import HeldPiece, find_held_tip
from orbit.agent.domain.mounts import (
    CODER,
    WORKROOM,
    CheckoutMount,
    ContractMount,
    Mount,
    MountPaths,
    SpecMount,
    UploadsMount,
    find_check_binds,
    find_leftover_excludes,
    place_mounts,
)
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.proofs import HiddenVariant
from orbit.agent.domain.spec_folder import SpecExclusion
from orbit.execution.cancelling import waited_out
from orbit.protocol import GIT_FAILED, ErrorOccurred

NO_CONTRACTS = "This workspace can't write a pair's contract for its run."

NO_SPEC_COPIES = "This workspace can't write Orbit's copy of the spec folder for its run."

SPEC_COPY = "spec-copy"

ReadSpecMounts = Callable[[str], Awaitable[tuple[SpecMount, ...]]]
"""The mounts of Orbit's copy of the spec folder for a run whose checkout starts on the commit
given. Raises :class:`TreeFailed` when git can't list or read the folder there."""


async def _write_no_contract(contract: Contract) -> str:
    raise ContractFilesFailed(NO_CONTRACTS)


class _NoSpecCopies:
    async def write(self, directory: str, spec: SpecMount) -> None:
        raise SpecCopyFailed(NO_SPEC_COPIES)

    async def seat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        raise SpecCopyFailed(NO_SPEC_COPIES)

    async def unseat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        raise SpecCopyFailed(NO_SPEC_COPIES)

    async def clear(self, checkout: str, excludes: Collection[str]) -> None:
        return None

    async def put(self, checkout: str, folder: str, files: Mapping[str, str | None]) -> None:
        raise SpecCopyFailed(NO_SPEC_COPIES)

    async def write_variant(self, directory: str, source: str, variant: HiddenVariant) -> None:
        raise SpecCopyFailed(NO_SPEC_COPIES)

    async def write_hidden(self, directory: str, files: Mapping[str, str]) -> None:
        raise SpecCopyFailed(NO_SPEC_COPIES)


NO_SPEC_COPY_FILES: SpecCopies = _NoSpecCopies()


@dataclass(frozen=True)
class RunPlace:
    """Where a run works; ``start`` is the commit its checkout starts on, the one Orbit vouches
    for in the coder's tree, none without a checkout, and ``checkout`` the path of the run's own
    checkout, which :meth:`RunMounts.move_checkout` can move, none in the coder's tree;
    ``waiting`` holds the ids of the tasks whose work waiting to merge that checkout holds, as
    one following the coder's committed work does."""

    root: str
    workdir: str
    binds: tuple[BindMount, ...]
    uploads: str | None = None
    start: str | None = None
    checkout: str | None = None
    waiting: tuple[str, ...] = ()


@dataclass(frozen=True)
class MountSite:
    """Where a run's mounts are made: the coder's ``tree``, the ``publish`` of what goes wrong on
    the way out, the configured ``spec_folder``, if any, each piece of Orbit's own work waiting
    to merge in the tree, oldest first, ``held``, and the ids of their tasks in the same order,
    ``waiting``."""

    tree: CoderTree
    publish: Publish
    spec_folder: str | None
    held: tuple[HeldPiece, ...]
    waiting: tuple[str, ...] = ()


@dataclass(frozen=True)
class VouchedStart:
    """The ``commit`` of the coder's tree Orbit vouches for, and the ids of the tasks whose work
    waiting to merge it holds, ``waiting``."""

    commit: str
    waiting: tuple[str, ...]


async def find_vouched_start(tree: CoderTree, held: Sequence[HeldPiece]) -> str:
    """The commit of the coder's ``tree`` Orbit vouches for: the tip of its own waiting work,
    the pieces in ``held``, as :func:`find_held_tip` finds it, else the base's tip; commits an
    agent made itself in a run that didn't land are left out. Raises :class:`TreeFailed` when git
    can't list them."""
    _, tip = await _find_base_and_tip(tree, held)
    return tip


async def read_vouched_start(site: MountSite) -> VouchedStart:
    """The commit :func:`find_vouched_start` finds in ``site``'s tree, with the tasks of
    ``site``'s waiting work when it's that work's tip, none when it's the base's. Raises
    :class:`TreeFailed` as :func:`find_vouched_start` does."""
    base, tip = await _find_base_and_tip(site.tree, site.held)
    return VouchedStart(tip, () if tip == base else site.waiting)


async def _find_base_and_tip(tree: CoderTree, held: Sequence[HeldPiece]) -> tuple[str, str]:
    base = await tree.base_commit()
    if not held:
        return base, base
    return base, find_held_tip(await tree.list_commits(base, await tree.head()), base, held)


def _find_own_checkout(mounts: Sequence[Mount], checkouts: tuple[str, ...]) -> str | None:
    checkout = next((mount for mount in mounts if isinstance(mount, CheckoutMount)), None)
    if checkout is None or checkout.target == CODER:
        return None
    return checkouts[0]


async def _find_start(mounts: Sequence[Mount], site: MountSite) -> str | None:
    checkout = next((mount for mount in mounts if isinstance(mount, CheckoutMount)), None)
    if checkout is None:
        return None
    if checkout.target == CODER:
        return await find_vouched_start(site.tree, site.held)
    return checkout.commit


@dataclass(frozen=True)
class HandedFiles:
    """How the files handed to runs are written: a pair's ``contracts`` and Orbit's
    ``spec_copies``; without one, a run mounting what it writes fails."""

    contracts: WriteContract = _write_no_contract
    spec_copies: SpecCopies = NO_SPEC_COPY_FILES


NO_HANDED_FILES = HandedFiles()


class RunMounts:
    def __init__(
        self,
        workspace_id: str,
        checkouts: Checkouts,
        mirror: str,
        uploads: MakeUploads,
        handed: HandedFiles = NO_HANDED_FILES,
    ) -> None:
        self.workspace_id = workspace_id
        self._checkouts = checkouts
        self._mirror = mirror
        self._make_uploads = uploads
        self._write_contract = handed.contracts
        self._spec_copies = handed.spec_copies
        self._names = NumberedCheckouts(checkouts, workspace_id)

    @asynccontextmanager
    async def materialize(
        self, mounts: Sequence[Mount], site: MountSite, keep: bool, read_spec: ReadSpecMounts
    ) -> AsyncIterator[RunPlace]:
        """The place a run with ``mounts`` works, made with ``site``, with the mounts of Orbit's
        copy of the spec folder ``read_spec`` gives for the commit its checkout starts on once
        made, the place's ``start``: the commit of the coder's tree Orbit vouches for, as
        :func:`find_vouched_start` finds it, or the commit of a checkout of its own; a run's own
        checkout or workroom is dropped on the way out.

        Raises :class:`TreeFailed` when a checkout or a workroom can't be made, or the copy read,
        :class:`ContractFilesFailed` when a contract's files can't be written, and
        :class:`SpecCopyFailed` when Orbit's copy of the spec folder can't be written or seated, or
        the lines an earlier copy left in the coder's checkout can't be cleared. A
        failure to drop a run's checkout, workroom or copy, or to unseat the copy's folder, is
        published rather than raised, so the run's result, or its exception, stands.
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
            start = await _find_start(mounts, site)
            placed = (*mounts, *(() if start is None else await read_spec(start)))
            spec = await stack.enter_async_context(self._enter_spec(placed, checkouts, site))
            paths = MountPaths(checkouts, self._mirror, uploads, workroom, contract, spec)
            place = place_mounts(placed, paths)
            root = checkouts[0] if workroom is None else workroom
            own = _find_own_checkout(mounts, checkouts)
            yield RunPlace(root, place.workdir, place.binds, uploads, start, own)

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

    async def move_checkout(self, path: str, commit: str) -> None:
        """Move the run's own checkout at ``path`` to ``commit``, keeping its path, as
        :meth:`Checkouts.move` does. Raises :class:`TreeFailed` when it can't be moved, the checkout
        left at its old commit."""
        await self._checkouts.move(path, commit)

    async def _make_uploads_for(self, mounts: Sequence[Mount]) -> str | None:
        wanted = any(isinstance(mount, UploadsMount) for mount in mounts)
        return await self._make_uploads() if wanted else None

    async def put_spec_files(
        self, checkout: str, folder: str, files: Mapping[str, str | None]
    ) -> None:
        """Write Orbit's copy's ``files`` into ``folder`` of the checkout at ``checkout`` for its
        next commit, as :meth:`SpecCopies.put` does. Raises :class:`SpecCopyFailed` when they can't
        be written."""
        await self._spec_copies.put(checkout, folder, files)

    async def write_contract(self, contract: Contract) -> str:
        """Write ``contract``'s files for the runs that mount it, unless an earlier write did;
        returns their directory. Raises :class:`ContractFilesFailed` when they can't be written."""
        return await self._write_contract(contract)

    async def _write_contract_for(self, mounts: Sequence[Mount]) -> str | None:
        contract = next((mount for mount in mounts if isinstance(mount, ContractMount)), None)
        return None if contract is None else await self._write_contract(contract.contract)

    @asynccontextmanager
    async def enter_check_binds(
        self, mounts: Sequence[Mount], checkout: str, site: MountSite
    ) -> AsyncIterator[tuple[BindMount, ...]]:
        """The binds the checks over the checkout at ``checkout`` take of ``mounts``: the contract's
        and Orbit's copy of the spec folder's, the copy made afresh, then unseated and dropped on
        the way out. Raises as :meth:`materialize` does; failing to unseat or drop the copy is
        published."""
        contract = await self._write_contract_for(mounts)
        async with self._enter_spec(mounts, (checkout,), site) as spec:
            paths = MountPaths((checkout,), self._mirror, None, None, contract, spec)
            yield find_check_binds(place_mounts(mounts, paths).binds)

    @asynccontextmanager
    async def _enter_spec(
        self, mounts: Sequence[Mount], checkouts: tuple[str, ...], site: MountSite
    ) -> AsyncIterator[str | None]:
        await self._clear_leftovers(mounts, checkouts, site.spec_folder)
        spec = next((mount for mount in mounts if isinstance(mount, SpecMount)), None)
        if spec is None:
            yield None
            return
        name = self._names.number(SPEC_COPY)
        path = await self._checkouts.make_workroom(self.workspace_id, name)
        try:
            await self._spec_copies.write(path, spec)
            await self._spec_copies.seat(checkouts[0], spec.folder, spec.exclusion)
            try:
                yield path
            finally:
                await waited_out(self._unseat(checkouts[0], spec, site.publish))
        finally:
            await waited_out(self._drop(path, site.publish))

    async def _clear_leftovers(
        self, mounts: Sequence[Mount], checkouts: tuple[str, ...], configured: str | None
    ) -> None:
        leftovers = find_leftover_excludes(mounts, configured)
        if leftovers:
            await self._spec_copies.clear(checkouts[0], leftovers)

    async def _unseat(self, checkout: str, spec: SpecMount, publish: Publish) -> None:
        try:
            await self._spec_copies.unseat(checkout, spec.folder, spec.exclusion)
        except SpecCopyFailed as exc:
            message = f"Git in {checkout} may still ignore {spec.folder}: {exc}"
            await publish(ErrorOccurred(code=GIT_FAILED, message=message))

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
