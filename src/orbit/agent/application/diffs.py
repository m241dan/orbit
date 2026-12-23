from collections.abc import Sequence

from orbit.agent.application.ports import CoderTree, TreeFailed
from orbit.agent.domain.reviews import word_unshown_diff


async def show_diff(tree: CoderTree, commits: Sequence[str]) -> str:
    try:
        return await tree.show(commits)
    except TreeFailed as exc:
        return word_unshown_diff(str(exc))
