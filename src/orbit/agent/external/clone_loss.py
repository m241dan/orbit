import asyncio
from pathlib import Path

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.purging import word_clone_losses, word_unchecked_clone
from orbit.agent.external.git_tree import find_commit, read_git_lines, read_worktree_lines
from orbit.agent.external.repository import find_git_common_dir

_BRANCHES = ("for-each-ref", "--format=%(refname:short)", "refs/heads")


async def clone_loss(path: Path) -> list[str]:
    """What deleting the clone at ``path`` would lose, a line each; none when it's gone, and a line
    saying so, rather than raising, when git can't tell."""
    if not await asyncio.to_thread(path.is_dir):
        return []
    try:
        changed = await _changed(path)
        stashes = await read_git_lines(path, "stash", "list")
        branches = await read_git_lines(path, *_BRANCHES)
        unpushed = [(branch, await _unpushed(path, branch)) for branch in branches]
        detached = await _detached(path)
    except TreeFailed as exc:
        return word_unchecked_clone(str(exc))
    return word_clone_losses(changed, len(stashes), unpushed, detached)


async def _changed(path: Path) -> int:
    listed = await _list_worktrees(path)
    trees = [
        Path(line.removeprefix("worktree ")) for line in listed if line.startswith("worktree ")
    ]
    changed = 0
    for tree in trees:
        if await asyncio.to_thread(tree.is_dir):
            changed += len(await read_git_lines(tree, "status", "--porcelain"))
    return changed


async def _list_worktrees(path: Path) -> list[str]:
    common = await find_git_common_dir(str(path))
    common_dir = None if common is None else Path(common)
    return await read_worktree_lines(path, common_dir, "list", "--porcelain")


async def _unpushed(path: Path, branch: str) -> int:
    (count,) = await read_git_lines(
        path, "rev-list", "--count", f"refs/heads/{branch}", "--not", "--remotes"
    )
    return int(count)


async def _detached(path: Path) -> int:
    if await find_commit(path, "HEAD") is None:
        return 0
    (count,) = await read_git_lines(
        path, "rev-list", "--count", "HEAD", "--not", "--branches", "--remotes"
    )
    return int(count)
