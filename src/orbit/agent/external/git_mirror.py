"""A workspace's mirror of its repository: a bare repository in orbit's state directory that
fetches the main checkout's branches and tags, which shared checkouts borrow objects from.

Only ``refs/heads/*`` and ``refs/tags/*`` are fetched, so a pruning fetch leaves
``refs/orbit/*``, the refs that keep checkouts' borrowed objects, alone; and ``gc.auto`` is 0,
so git never prunes on its own.

Work on one mirror, making it and fetching into it, holds that mirror's lock: two makes would
race to rename into place, and two fetches contend for its ref locks.
"""

import asyncio
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.habitats import is_path_segment
from orbit.agent.external.git import git

MIRRORS_DIR = "mirrors"
"""The folder in the state directory the mirrors are kept in."""
FETCHED = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
"""The mirror's fetch refspecs: the main checkout's branches and tags, and nothing else."""

# One per mirror's path, so every GitMirror for one workspace shares it.
_LOCKS: dict[Path, asyncio.Lock] = {}


async def run_git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    """What ``git args`` prints to stdout in ``cwd``, with the variables in ``env``, if given,
    set over orbit's own environment.

    Raises ``TreeFailed`` with git's message when it fails.
    """
    result = await git(cwd, *args, env=env)
    if not result.ok:
        raise TreeFailed(f"git {args[0]} failed: {result.message}")
    return result.text


def find_mirror_path(state_dir: Path | str, workspace_id: str) -> Path | None:
    """Where the mirror of the workspace ``workspace_id`` is kept in ``state_dir``; none when
    its id isn't one path segment, so it can't name one."""
    return _build_mirror_path(state_dir, workspace_id) if is_path_segment(workspace_id) else None


def _build_mirror_path(state_dir: Path | str, workspace_id: str) -> Path:
    """Where the mirror of the workspace ``workspace_id`` would be kept in ``state_dir``, its
    id unchecked."""
    return Path(state_dir) / MIRRORS_DIR / f"{workspace_id}.git"


class GitMirror:
    """The mirror of the workspace ``workspace_id``'s repository, whose main checkout is at
    ``main_root``, kept in ``state_dir``."""

    def __init__(self, state_dir: Path | str, workspace_id: str, main_root: str) -> None:
        self._workspace_id = workspace_id
        self._main_root = main_root
        # Unchecked, so a mirror of a bad id can still be built and refuse in sync.
        self.path = _build_mirror_path(state_dir, workspace_id)

    @property
    def lock(self) -> asyncio.Lock:
        """The lock held by whatever makes this mirror or fetches into it."""
        return _LOCKS.setdefault(self.path, asyncio.Lock())

    async def sync(self) -> str:
        """Catch the mirror up with the main checkout, pruning what it no longer has, making
        the mirror first if there isn't one; returns its path.

        Raises ``TreeFailed`` when the workspace id isn't one path segment, or git fails.
        """
        if not is_path_segment(self._workspace_id):
            raise TreeFailed(f"{self._workspace_id!r} can't name a mirror.")
        async with self.lock:
            if not self.path.is_dir():
                await self._create()
            await run_git(self.path, "fetch", "--prune", "--quiet", "origin")
        return str(self.path)

    async def _create(self) -> None:
        """Make the mirror, empty, under a name of its own and then renamed into place, so one
        that stops partway leaves nothing at its path.

        Raises ``TreeFailed`` when it can't be made.
        """
        building = _make_building_dir(self.path)
        try:
            await run_git(building, "init", "--bare", "--quiet")
            await run_git(building, "config", "remote.origin.url", self._main_root)
            for refspec in FETCHED:
                await run_git(building, "config", "--add", "remote.origin.fetch", refspec)
            await run_git(building, "config", "gc.auto", "0")
            building.rename(self.path)
        except OSError as error:
            raise TreeFailed(f"Couldn't make the mirror {self.path}: {error}") from error
        finally:
            shutil.rmtree(building, ignore_errors=True)


def _make_building_dir(mirror: Path) -> Path:
    """A new, empty directory beside ``mirror`` to build it in, named for it with a leading
    dot and unlike any other.

    Raises ``TreeFailed`` when it can't be made.
    """
    try:
        mirror.parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=f".{mirror.name}.", dir=mirror.parent))
    except OSError as error:
        raise TreeFailed(f"Couldn't make a mirror in {mirror.parent}: {error}") from error
