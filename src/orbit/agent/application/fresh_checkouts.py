"""Fresh checkouts made from a workspace's mirror: the one rule the run mounts, the container
steps and the habitat checkouts share, that a checkout made under a name replaces one an earlier
orbit left under it."""

from orbit.agent.application.ports import Checkouts


async def make_fresh_checkout(
    checkouts: Checkouts, workspace_id: str, commit: str, name: str
) -> str:
    """The path of a fresh checkout ``name`` of the workspace ``workspace_id`` at ``commit``,
    made through ``checkouts``, one left by an earlier orbit under its name dropped first.
    Raises :class:`TreeFailed` when git fails, dropping the leftover included."""
    left = await checkouts.find(workspace_id, name)
    if left is not None:
        await checkouts.drop(left)
    return await checkouts.make(workspace_id, commit, name)
