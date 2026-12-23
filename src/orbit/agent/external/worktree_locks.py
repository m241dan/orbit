import asyncio
from pathlib import Path

_LOCK_BY_COMMON_DIR: dict[Path, asyncio.Lock] = {}


def find_worktree_lock(common_dir: Path) -> asyncio.Lock:
    """The lock every ``git worktree`` command that lists or changes the worktrees of the
    repository at ``common_dir`` holds, as git fails when two run at once."""
    return _LOCK_BY_COMMON_DIR.setdefault(common_dir, asyncio.Lock())
