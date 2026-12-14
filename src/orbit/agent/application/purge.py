"""Purging a workspace, as ``orbit db forget`` and a server removing a workspace with ``purge``
both do: deleting everything orbit keeps of it, its checkouts and mirror included, and, for a
clone orbit made, its directory, unless another orbit holds it or that would lose work its
remote, or the main repository, doesn't have."""

from orbit.agent.application.cleanups import clean_up
from orbit.agent.application.ports import HabitatRuntime, WorkspaceDeletion, WorkspacePurging
from orbit.agent.domain.purging import Purged, PurgeRefused, check_purgeable, word_unregistered
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.protocol import BUSY


async def purge(purging: WorkspacePurging, key: str) -> Purged:
    """What purging the workspace whose path or id is ``key`` deleted: found, held, checked for
    what it would lose, stopped and deleted through ``purging``. Raises
    :class:`PurgeRefused`, having deleted nothing, as ``invalid`` if none is registered so or
    deleting its clone or the coder's checkout would lose work, and as ``busy`` if another
    orbit holds it; what ``purging`` raises if it fails."""
    workspace = await purging.find(key)
    if workspace is None:
        raise PurgeRefused(word_unregistered(key))
    async with purging.held(workspace) as holder:
        if holder is not None:
            raise PurgeRefused(holder, BUSY)
        # Checked last before the deletion, so no work done since is lost.
        check_purgeable(workspace, await purging.losses(workspace))
        await purging.stop(workspace)
        return await purging.delete(workspace)


async def erase(
    deletion: WorkspaceDeletion, workspace: RegisteredWorkspace, runtime: HabitatRuntime | None
) -> Purged:
    """What deleting what orbit keeps of ``workspace`` through ``deletion`` deleted: its files
    first, its fallback files, session locks, uploads, if it's a clone orbit made, its
    directory, never a directory orbit didn't clone into, and its checkouts and mirror, then its
    records, so a failure partway leaves it registered for purging again, and last, if habitats
    are on, every image of it ``runtime`` keeps and then its run network, a failure of either
    recorded on the span current rather than raised."""
    files = await deletion.remove_fallback_files(workspace)
    await deletion.remove_session_locks(workspace.id)
    uploads = await deletion.remove_uploads(workspace.path)
    clone = workspace.path if workspace.managed else None
    if clone is not None:
        await deletion.remove_clone(clone)
    # The checkouts before the mirror whose objects they borrow, so a checkout left by a failure
    # can still say what it holds.
    await deletion.remove_checkouts(workspace.id)
    await deletion.remove_mirror(workspace.id)
    sessions = await deletion.remove_records(workspace.id)
    if runtime is not None:
        # Workspace ids are never used again, so nothing would ever remove these otherwise,
        # and each run network holds a subnet of the runner's pool until it's removed.
        await clean_up(_remove_images(runtime, workspace.id))
        await clean_up(runtime.remove_network(workspace.id))
    return Purged(workspace, sessions, files, uploads, clone)


async def _remove_images(runtime: HabitatRuntime, workspace_id: str) -> None:
    """Remove every image ``runtime`` keeps of the workspace ``workspace_id``, but those a
    container uses."""
    await runtime.remove_images(workspace_id, frozenset())
