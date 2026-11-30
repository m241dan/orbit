"""Whether a task changed any files: the working tree's content, as a git tree, to compare."""

import asyncio
import shutil
import tempfile
from pathlib import Path

from orbit.agent.external.git import GitUnavailable, git


async def write_workspace_tree(root: Path | str) -> str | None:
    """Write the files git sees under ``root`` (tracked, plus untracked ones not ignored) as a
    git tree, through a temporary copy of the index, so the repository's own index is never
    touched; returns the tree's id, the same for the same content, names and modes.

    ``None`` when ``root`` isn't in a git work tree or git can't be run or fails, so the
    caller can't tell whether anything changed.
    """
    try:
        return await _write_tree(root)
    except GitUnavailable:
        return None


async def _write_tree(root: Path | str) -> str | None:
    """The id of the tree of ``root``'s working tree, written through a temporary index in a
    scratch directory removed afterwards; ``None`` when git fails or the index can't be
    copied."""
    located = await git(root, "rev-parse", "--git-path", "index", stderr=False)
    if not located.ok:
        return None
    with tempfile.TemporaryDirectory(prefix="orbit-index-") as scratch:
        index = Path(scratch) / "index"
        # A copy keeps the index's stat cache, so unchanged files aren't hashed again.
        if not await asyncio.to_thread(_copy_index, Path(root) / located.text, index):
            return None
        env = {"GIT_INDEX_FILE": str(index)}
        added = await git(root, "add", "-A", stderr=False, env=env)
        if not added.ok:
            return None
        written = await git(root, "write-tree", stderr=False, env=env)
        return written.text if written.ok else None


def _copy_index(source: Path, target: Path) -> bool:
    """Copy the index ``source`` to ``target``, leaving ``target`` absent when there's no
    index yet; returns whether it could be read."""
    try:
        shutil.copyfile(source, target)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True
