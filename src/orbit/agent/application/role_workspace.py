from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.carried_proofs import (
    ProofsUnread,
    SessionProofs,
    read_session_proofs,
)
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import CoderTree, TreeFailed
from orbit.agent.application.run_mounts import MountSite, RunMounts, RunPlace
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import (
    NO_HANDED,
    Handed,
    MountsFor,
    SpecCopy,
    choose_mounts,
    choose_review_checkout,
    is_spec_mounted,
)
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.proofs import StoredProof, find_spec_candidates, find_spec_folder
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.spec_folder import (
    build_spec_copy,
    choose_spec_exclusion,
    find_tracked_marker,
    word_spec_copy_proofs_unread,
)
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal

LANDED_WORKSPACE: Workspace = "worktree"


@dataclass(frozen=True)
class RunTask:
    """The task a run is for: its ``role``, the pair's ``contract`` it's handed, if any, and the
    ``proofs`` it carries."""

    role: str
    contract: Contract | None = None
    proofs: tuple[StoredProof, ...] = ()


@asynccontextmanager
async def place_for(
    where: Workspace,
    desk: AgentDesk,
    keep: bool = False,
    mounts_for: MountsFor = "other-run",
    task: RunTask | None = None,
) -> AsyncIterator[RunPlace]:
    """Raises :class:`TreeFailed` when readying the tree or making a checkout fails, or the
    workspace isn't a git repository."""
    mounts, site = _find_run_home(desk)
    commit = await site.tree.base_commit()
    handed = await _read_handed(desk, site, where, commit, task)
    chosen = choose_mounts(where, commit, mounts.workspace_id, mounts_for, handed)
    async with mounts.materialize(chosen, site, keep) as place:
        yield place


@asynccontextmanager
async def enter_review_place(
    desk: AgentDesk, workspace: Workspace, commit: str, task: RunTask | None = None
) -> AsyncIterator[RunPlace]:
    """The checkout is dropped on the way out. Raises :class:`TreeFailed` when making it fails,
    or the workspace isn't a git repository."""
    mounts, site = _find_run_home(desk)
    kind = choose_review_checkout(workspace)
    handed = await _read_handed(desk, site, kind, commit, task)
    chosen = choose_mounts(kind, commit, mounts.workspace_id, "other-run", handed)
    async with mounts.materialize(chosen, site, False) as place:
        yield place


@asynccontextmanager
async def enter_recheck_binds(
    desk: AgentDesk, task: RunTask, checkout: str
) -> AsyncIterator[tuple[BindMount, ...]]:
    """The binds a recheck of ``task``'s work in the coder's checkout at ``checkout`` gives its
    steps: the contract's, and those of Orbit's copy of the spec folder, built from the base as it
    is now and dropped on the way out. Raises :class:`TreeFailed` as :func:`place_for` does."""
    mounts, site = _find_run_home(desk)
    commit = await site.tree.base_commit()
    handed = await _read_handed(desk, site, LANDED_WORKSPACE, commit, task)
    chosen = choose_mounts(LANDED_WORKSPACE, commit, mounts.workspace_id, "other-run", handed)
    async with mounts.enter_check_binds(chosen, checkout, site) as binds:
        yield binds


async def _read_handed(
    desk: AgentDesk, site: MountSite, kind: Workspace, commit: str, task: RunTask | None
) -> Handed:
    if task is None:
        return NO_HANDED
    if not is_spec_mounted(kind, task.role):
        return Handed(task.contract)
    session = await _list_session_proofs(desk.session_proofs, task)
    spec = await _read_spec_copy(site.tree, site.spec_folder, commit, (task, session))
    return Handed(task.contract, spec)


async def _list_session_proofs(read: SessionProofs, task: RunTask) -> Sequence[StoredProof]:
    if not task.proofs:
        return ()
    session = await read_session_proofs(read, word_spec_copy_proofs_unread)
    return () if isinstance(session, ProofsUnread) else session


async def _read_spec_copy(
    tree: CoderTree,
    configured: str | None,
    commit: str,
    proofs: tuple[RunTask, Sequence[StoredProof]],
) -> SpecCopy:
    task, session = proofs
    listed = await tree.list_tracked_under(commit, find_spec_candidates(configured))
    folder = find_spec_folder(listed, configured)
    exclusion = choose_spec_exclusion(listed, folder)
    base = await tree.read_tracked_under(commit, folder) if exclusion == "tracked" else ()
    files = build_spec_copy(folder, find_tracked_marker(folder, base), task.proofs, session)
    return SpecCopy(task.role, folder, files, exclusion, tuple(base))


def _find_run_home(desk: AgentDesk) -> tuple[RunMounts, MountSite]:
    agents = desk.agents
    if agents.mounts is None or agents.tree is None:
        raise TreeFailed(word_work_refusal(NOT_A_REPOSITORY))
    return agents.mounts, MountSite(agents.tree, desk.publish, agents.spec_folder)
