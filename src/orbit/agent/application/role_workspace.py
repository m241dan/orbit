from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.run_mounts import MountSite, RunMounts, RunPlace
from orbit.agent.domain.mounts import MountsFor, choose_mounts, choose_review_checkout
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.roles import Workspace
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal


@asynccontextmanager
async def place_for(
    where: Workspace,
    desk: AgentDesk,
    keep: bool = False,
    mounts_for: MountsFor = "other-run",
    contract: Contract | None = None,
) -> AsyncIterator[RunPlace]:
    """Raises :class:`TreeFailed` when readying the tree or making a checkout fails, or the
    workspace isn't a git repository."""
    mounts, site = _find_run_home(desk)
    commit = await site.tree.base_commit()
    chosen = choose_mounts(where, commit, mounts.workspace_id, mounts_for, contract)
    async with mounts.materialize(chosen, site, keep) as place:
        yield place


@asynccontextmanager
async def enter_review_place(
    desk: AgentDesk, workspace: Workspace, commit: str
) -> AsyncIterator[RunPlace]:
    """The checkout is dropped on the way out. Raises :class:`TreeFailed` when making it fails,
    or the workspace isn't a git repository."""
    mounts, site = _find_run_home(desk)
    kind = choose_review_checkout(workspace)
    chosen = choose_mounts(kind, commit, mounts.workspace_id, "other-run")
    async with mounts.materialize(chosen, site, False) as place:
        yield place


def _find_run_home(desk: AgentDesk) -> tuple[RunMounts, MountSite]:
    agents = desk.agents
    if agents.mounts is None or agents.tree is None:
        raise TreeFailed(word_work_refusal(NOT_A_REPOSITORY))
    return agents.mounts, MountSite(agents.tree, desk.publish)
