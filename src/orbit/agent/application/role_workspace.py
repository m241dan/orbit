"""Where an agent works, as its role's ``workspace`` says: the coder's checkout of the workspace's
mirror, a run's own checkout of it at a commit, or an empty workroom, with the binds a container
of the run mounts, the run's own dropped after it, however it ends. A workspace that isn't a git
repository has no such place, and a run there is refused."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.run_mounts import MountSite, RunMounts, RunPlace
from orbit.agent.domain.mounts import MountsFor, choose_mounts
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
    """The place an agent whose role works ``where`` runs in with ``desk``'s agents, for the run
    ``mounts_for`` says, of a paired task working to ``contract``, if given: the checkouts of
    the workspace's mirror the role's mounts name, with their binds, the contract's files among
    them, as :meth:`RunMounts.materialize` makes them, the coder's readied keeping the changes
    left in it if ``keep``.

    Readying the tree or making a checkout raises :class:`TreeFailed` as the tree or the
    checkouts do, and so does a workspace that isn't a git repository, as
    :func:`_find_run_home` says.
    """
    mounts, site = _find_run_home(desk)
    commit = await site.tree.base_commit()
    chosen = choose_mounts(where, commit, mounts.workspace_id, mounts_for, contract)
    async with mounts.materialize(chosen, site, keep) as place:
        yield place


@asynccontextmanager
async def enter_snapshot_place(desk: AgentDesk, commit: str) -> AsyncIterator[RunPlace]:
    """The place an agent reviewing ``commit`` runs in with ``desk``'s agents: a read-only
    checkout of the workspace's mirror at it, dropped on the way out, as
    :meth:`RunMounts.materialize` makes it. Making it raises :class:`TreeFailed` as the
    checkouts do, and as :func:`_find_run_home` does."""
    mounts, site = _find_run_home(desk)
    chosen = choose_mounts("snapshot", commit, mounts.workspace_id, "other-run")
    async with mounts.materialize(chosen, site, False) as place:
        yield place


def _find_run_home(desk: AgentDesk) -> tuple[RunMounts, MountSite]:
    """What makes the places ``desk``'s agents run in, and the site they're made at: its
    agents' mounts and their tree, which a git repository's agents have.

    Raises :class:`TreeFailed`, worded as work refused in a plain directory is, without them:
    orbit runs agents only in git repositories, so a turn no command's refusal stopped ends
    there, unstarted.
    """
    agents = desk.agents
    if agents.mounts is None or agents.tree is None:
        raise TreeFailed(word_work_refusal(NOT_A_REPOSITORY))
    return agents.mounts, MountSite(agents.tree, desk.publish)
