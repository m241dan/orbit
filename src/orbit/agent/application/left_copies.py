"""The copies an earlier orbit left in the tree's copies' folder, as one that stopped while a
pair's integration checks ran in theirs does: dropped as the orbit owning the repository
starts, when none is in use yet."""

from orbit.agent.application.ports import CoderTree, Publish, TreeFailed
from orbit.protocol import GIT_FAILED, ErrorOccurred


async def drop_left_copies(tree: CoderTree, publish: Publish) -> None:
    """Drop each copy in ``tree``'s copies' folder that this tree didn't make, publishing why
    with ``publish`` when they can't be listed, and for each that can't be dropped, which is
    left over."""
    try:
        left = await tree.copies()
    except TreeFailed as exc:
        await publish(ErrorOccurred(code=GIT_FAILED, message=f"Couldn't list the copies: {exc}"))
        return
    for path in left:
        try:
            await tree.drop_copy(path)
        except TreeFailed as exc:
            message = f"The copy at {path} couldn't be removed and is left over: {exc}"
            await publish(ErrorOccurred(code=GIT_FAILED, message=message))
