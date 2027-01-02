from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial

from orbit.agent.application.carried_proofs import list_copy_session_commands
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import CoderTree, TreeFailed
from orbit.agent.application.run_mounts import (
    MountSite,
    RunMounts,
    RunPlace,
    VouchedStart,
    read_vouched_start,
)
from orbit.agent.application.spec_change import CarriedSpec, read_base_spec_copy
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import (
    NO_HANDED,
    Handed,
    MountsFor,
    RunShape,
    SpecCopy,
    SpecMount,
    choose_mounts,
    choose_review_checkout,
    choose_spec_mounts,
    is_following_coder,
    is_spec_mounted,
)
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.proofs import OfferedCommand, StoredProof
from orbit.agent.domain.roles import Workspace
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal

LANDED_WORKSPACE: Workspace = "worktree"


@dataclass(frozen=True)
class RunTask:
    """The task a run is for: its ``role``, the pair's ``contract`` it's handed, if any, the
    ``proofs`` it carries, the changes to the spec folder its appeals ``agreed``, and its
    ``shape``, a conversation's turns or a task's run."""

    role: str
    contract: Contract | None = None
    proofs: tuple[StoredProof, ...] = ()
    agreed: Mapping[str, str | None] = field(default_factory=dict)
    shape: RunShape = "task-run"


@asynccontextmanager
async def place_for(
    where: Workspace,
    desk: AgentDesk,
    keep: bool = False,
    mounts_for: MountsFor = "other-run",
    task: RunTask | None = None,
) -> AsyncIterator[RunPlace]:
    """Orbit's copy of the spec folder a run of ``task`` mounts starts from the commit its
    checkout starts on, held work beneath it included. Raises :class:`TreeFailed` when readying
    the tree, making a checkout or reading the copy fails, or the workspace isn't a git
    repository. A checkout following the coder's committed work, a conversation's as ``task``'s
    shape says, starts at the commit :func:`read_vouched_start` finds, held work included; any
    other, a task run's or one with no task among them, at the base's."""
    mounts, site = _find_run_home(desk)
    start = await _find_checkout_start(where, _find_shape(task), site)
    chosen = choose_mounts(
        where, start.commit, mounts.workspace_id, mounts_for, _choose_handed(task)
    )
    read_spec = partial(_read_spec_mounts, desk, site, where, task)
    async with mounts.materialize(chosen, site, keep, read_spec) as place:
        yield replace(place, waiting=start.waiting)


async def catch_up_place(desk: AgentDesk, where: Workspace, place: RunPlace) -> RunPlace:
    """``place``, of workspace ``where``, with its own checkout, if it follows the coder's
    committed work, moved to the commit :func:`place_for` would start it at now, keeping its path
    and its other mounts; any other place as it is. Raises :class:`TreeFailed` when the commit
    can't be read or the checkout moved, the checkout left at its old commit."""
    if place.checkout is None or not is_following_coder(where, "conversation"):
        return place
    mounts, site = _find_run_home(desk)
    start = await read_vouched_start(site)
    if start.commit != place.start:
        await mounts.move_checkout(place.checkout, start.commit)
    return replace(place, start=start.commit, waiting=start.waiting)


async def _find_checkout_start(where: Workspace, shape: RunShape, site: MountSite) -> VouchedStart:
    if is_following_coder(where, shape):
        return await read_vouched_start(site)
    return VouchedStart(await site.tree.base_commit(), ())


@asynccontextmanager
async def enter_review_place(
    desk: AgentDesk, workspace: Workspace, commit: str, task: RunTask | None = None
) -> AsyncIterator[RunPlace]:
    """The checkout is dropped on the way out. Raises :class:`TreeFailed` when making it fails,
    or the workspace isn't a git repository."""
    mounts, site = _find_run_home(desk)
    kind = choose_review_checkout(workspace)
    chosen = choose_mounts(kind, commit, mounts.workspace_id, "other-run", _choose_handed(task))
    read_spec = partial(_read_spec_mounts, desk, site, kind, task)
    async with mounts.materialize(chosen, site, False, read_spec) as place:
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


def _find_shape(task: RunTask | None) -> RunShape:
    return "task-run" if task is None else task.shape


def _choose_handed(task: RunTask | None) -> Handed:
    return NO_HANDED if task is None else Handed(task.contract)


async def _read_spec_mounts(
    desk: AgentDesk, site: MountSite, kind: Workspace, task: RunTask | None, start: str
) -> tuple[SpecMount, ...]:
    if task is None or not is_spec_mounted(kind, task.role):
        return ()
    return choose_spec_mounts(kind, await _read_task_spec(desk, site, start, task))


async def _read_handed(
    desk: AgentDesk, site: MountSite, kind: Workspace, commit: str, task: RunTask
) -> Handed:
    if not is_spec_mounted(kind, task.role):
        return Handed(task.contract)
    return Handed(task.contract, await _read_task_spec(desk, site, commit, task))


async def _read_task_spec(desk: AgentDesk, site: MountSite, commit: str, task: RunTask) -> SpecCopy:
    session = await list_copy_session_commands(desk.session_commands, task.proofs)
    return await _read_spec_copy(site.tree, site.spec_folder, commit, (task, session))


async def _read_spec_copy(
    tree: CoderTree,
    configured: str | None,
    commit: str,
    proofs: tuple[RunTask, Sequence[OfferedCommand]],
) -> SpecCopy:
    task, session = proofs
    copy = await read_base_spec_copy(
        tree, configured, commit, CarriedSpec(task.proofs, session, task.agreed)
    )
    return SpecCopy(task.role, copy.folder, copy.files, copy.exclusion, copy.base)


def _find_run_home(desk: AgentDesk) -> tuple[RunMounts, MountSite]:
    agents = desk.agents
    if agents.mounts is None or agents.tree is None:
        raise TreeFailed(word_work_refusal(NOT_A_REPOSITORY))
    site = MountSite(
        agents.tree, desk.publish, agents.spec_folder, desk.held_pieces(), desk.waiting_tasks()
    )
    return agents.mounts, site
