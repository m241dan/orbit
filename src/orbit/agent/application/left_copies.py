from orbit.agent.application.ports import CoderTree, Publish, TreeFailed
from orbit.protocol import GIT_FAILED, ErrorOccurred


async def drop_left_copies(tree: CoderTree, publish: Publish) -> None:
    """Drop each copy in ``tree``'s copies' folder, publishing with ``publish`` rather than
    raising when they can't be listed or one can't be dropped."""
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
