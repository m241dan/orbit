import asyncio
import shutil
import tempfile
from pathlib import Path

from orbit.agent.external.git import GitUnavailable, git


async def write_workspace_tree(root: Path | str) -> str | None:
    """Leave the repository's own index untouched. ``None`` when ``root`` isn't in a git work
    tree or git can't be run or fails, so the caller can't tell whether anything changed."""
    try:
        return await _write_tree(root)
    except GitUnavailable:
        return None


async def _write_tree(root: Path | str) -> str | None:
    located = await git(root, "rev-parse", "--git-path", "index", stderr=False)
    if not located.ok:
        return None
    with tempfile.TemporaryDirectory(prefix="orbit-index-") as scratch:
        index = Path(scratch) / "index"
        if not await asyncio.to_thread(_copy_index_and_its_mtime, Path(root) / located.text, index):
            return None
        env = {"GIT_INDEX_FILE": str(index)}
        added = await git(root, "add", "-A", stderr=False, env=env)
        if not added.ok:
            return None
        written = await git(root, "write-tree", stderr=False, env=env)
        return written.text if written.ok else None


async def list_changed_paths(root: Path | str, before: str, after: str) -> list[str] | None:
    """``None`` when git can't be run or fails, so the caller can't tell which changed."""
    try:
        listed = await git(
            root,
            "diff-tree",
            "-r",
            "--name-only",
            "-z",
            "--no-renames",
            before,
            after,
            stderr=False,
        )
    except GitUnavailable:
        return None
    if not listed.ok:
        return None
    return [path for path in listed.output.decode(errors="replace").split("\0") if path]


def _copy_index_and_its_mtime(source: Path, target: Path) -> bool:
    try:
        shutil.copy2(source, target)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True
