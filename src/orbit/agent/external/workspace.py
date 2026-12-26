import asyncio
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

from orbit.agent.domain.knowledge import is_bundle_file
from orbit.agent.domain.trees import GitFailed, ListedPaths, WrittenTree
from orbit.agent.external.git import GitUnavailable, git
from orbit.agent.external.git_tree import GitCoderTree


async def write_workspace_tree(root: Path | str) -> WrittenTree:
    """Leave the repository's own index untouched."""
    try:
        return await _write_tree(root)
    except GitUnavailable:
        return GitFailed()


async def _write_tree(root: Path | str) -> WrittenTree:
    located = await git(root, "rev-parse", "--git-path", "index", stderr=False)
    if not located.ok:
        return GitFailed()
    with tempfile.TemporaryDirectory(prefix="orbit-index-") as scratch:
        index = Path(scratch) / "index"
        if not await asyncio.to_thread(_copy_index_and_its_mtime, Path(root) / located.text, index):
            return GitFailed()
        env = {"GIT_INDEX_FILE": str(index)}
        added = await git(root, "add", "-A", stderr=False, env=env)
        if not added.ok:
            return GitFailed()
        written = await git(root, "write-tree", stderr=False, env=env)
        return written.text if written.ok else GitFailed()


async def list_changed_paths(root: Path | str, before: str, after: str) -> ListedPaths:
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
        return GitFailed()
    if not listed.ok:
        return GitFailed()
    return [path for path in listed.output.decode(errors="replace").split("\0") if path]


def open_workspace_files(root: str) -> GitCoderTree:
    return GitCoderTree(root)


async def read_tree_bundle(root: Path | str, tree: str) -> Mapping[str, str]:
    files = GitCoderTree(str(root))
    tracked = await files.tracked_files(tree)
    return await files.read_files(tree, [path for path in tracked if is_bundle_file(path)])


def _copy_index_and_its_mtime(source: Path, target: Path) -> bool:
    try:
        shutil.copy2(source, target)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True
