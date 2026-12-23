"""One lock per repository for the ``git worktree`` commands that list or change its registered
worktrees, shared by everything in orbit that runs them.

Git can't run two of them on one repository at once: each reads every registered worktree, and
fails on one another is halfway through registering or removing ("failed to read
.git/worktrees/…/commondir")."""

import asyncio
from pathlib import Path

_LOCK_BY_COMMON_DIR: dict[Path, asyncio.Lock] = {}


def find_worktree_lock(common_dir: Path) -> asyncio.Lock:
    """The lock for ``git worktree`` commands on the repository whose shared git directory is
    ``common_dir``."""
    return _LOCK_BY_COMMON_DIR.setdefault(common_dir, asyncio.Lock())
