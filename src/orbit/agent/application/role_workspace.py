"""Where an agent works, as its role's ``workspace`` says: the coder's tree, a fresh snapshot of
the base commit, the user's checkout, an empty temporary directory or a fresh copy of the
workspace, a run's own directory removed after it, however it ends. While habitats are enabled,
each is a checkout of the workspace's mirror, or none, with the binds a container of the run
mounts."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import CoderTree, Copies, Publish, TreeFailed
from orbit.agent.application.role_copies import fresh_copy
from orbit.agent.application.run_mounts import MountSite, RunPlace, enter_temp_dir
from orbit.agent.application.snapshots import snapshot_of
from orbit.agent.domain.mounts import MountsFor, choose_mounts
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.roles import Workspace

NO_COPIES = "This workspace can't make copies for a role whose workspace is copy."


@asynccontextmanager
async def workspace_for(
    where: Workspace, desk: AgentDesk, keep: bool = False
) -> AsyncIterator[str]:
    """The directory an agent whose role works ``where`` runs in with ``desk``'s agents, on the
    host, as :func:`place_for` makes it."""
    async with place_for(where, desk, keep) as place:
        yield place.root


@asynccontextmanager
async def place_for(
    where: Workspace,
    desk: AgentDesk,
    keep: bool = False,
    mounts_for: MountsFor = "other-run",
    contract: Contract | None = None,
) -> AsyncIterator[RunPlace]:
    """The place an agent whose role works ``where`` runs in with ``desk``'s agents, for the run
    ``mounts_for`` says, of a paired task working to ``contract``, if given.

    While habitats are enabled, it's the checkouts of the workspace's mirror the role's mounts
    name, with their binds, the contract's files among them, as :meth:`RunMounts.materialize`
    makes them. Otherwise it's the one
    directory, with no binds: the coder's tree, readied for a task, keeping the changes left in
    it if ``keep``; a fresh snapshot of the base commit, dropped on the way out; the workspace's
    root, the user's checkout; a new empty temporary directory, removed on the way out; or a
    fresh copy of the workspace, removed on the way out. Without a tree, the worktree and a
    snapshot are the root, as agents work in place there.

    Readying the tree, making a snapshot, a checkout or a copy raises :class:`TreeFailed` as the
    tree, the checkouts or the copies do, as does a copy without agents that make them, and
    making a temporary directory :class:`TempDirFailed`.
    """
    agents = desk.agents
    mounts, tree = agents.mounts, agents.tree
    if mounts is None or tree is None:
        async with _enter_directory(where, desk, keep) as path:
            yield RunPlace(path, path, ())
        return
    commit = await tree.base_commit()
    chosen = choose_mounts(where, commit, mounts.workspace_id, mounts_for, contract)
    site = MountSite(tree, desk.publish)
    async with mounts.materialize(chosen, site, keep) as place:
        yield place


@asynccontextmanager
async def enter_snapshot_place(
    desk: AgentDesk, tree: CoderTree, commit: str
) -> AsyncIterator[RunPlace]:
    """The place an agent reviewing ``commit`` of ``tree`` runs in with ``desk``'s agents: a
    fresh snapshot of it, dropped on the way out, with no binds; while habitats are enabled, a
    read-only checkout of the workspace's mirror at it, as :meth:`RunMounts.materialize` makes
    it. Making either raises :class:`TreeFailed` as the tree or the checkouts do."""
    mounts = desk.agents.mounts
    if mounts is None:
        async with snapshot_of(tree, commit, desk.publish) as path:
            yield RunPlace(path, path, ())
        return
    chosen = choose_mounts("snapshot", commit, mounts.workspace_id, "other-run")
    site = MountSite(tree, desk.publish)
    async with mounts.materialize(chosen, site, False) as place:
        yield place


@asynccontextmanager
async def _enter_directory(where: Workspace, desk: AgentDesk, keep: bool) -> AsyncIterator[str]:
    """The directory an agent whose role works ``where`` runs in with ``desk``'s agents while
    habitats are off, as :func:`place_for` says."""
    agents = desk.agents
    tree = agents.tree
    if where == "copy":
        async with _copy(agents.copies, desk.publish) as path:
            yield path
    elif where == "none":
        async with enter_temp_dir(agents.temp_dirs) as path:
            yield path
    elif where == "checkout" or tree is None:
        yield agents.root
    elif where == "worktree":
        yield await tree.prepare(keep)
    else:
        async with snapshot_of(tree, await tree.base_commit(), desk.publish) as path:
            yield path


@asynccontextmanager
async def _copy(copies: Copies | None, publish: Publish) -> AsyncIterator[str]:
    """A fresh copy from ``copies``, removed on the way out, as :func:`fresh_copy` makes it;
    raises :class:`TreeFailed` without ``copies``."""
    if copies is None:
        raise TreeFailed(NO_COPIES)
    async with fresh_copy(copies, publish) as path:
        yield path
