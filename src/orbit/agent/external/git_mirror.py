import asyncio
from pathlib import Path

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.external.git_tree import read_git
from orbit.agent.external.moved_dirs import BuildingDirFailed, build_in_place
from orbit.wording import word_os_error

MIRRORS_DIR = "mirrors"
FETCHED = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")

_LOCK_BY_MIRROR_PATH: dict[Path, asyncio.Lock] = {}


def find_mirror_path(state_dir: Path | str, workspace_id: str) -> Path | None:
    return _build_mirror_path(state_dir, workspace_id) if is_path_segment(workspace_id) else None


def _build_mirror_path(state_dir: Path | str, workspace_id: str) -> Path:
    return Path(state_dir) / MIRRORS_DIR / f"{workspace_id}.git"


class GitMirror:
    def __init__(self, state_dir: Path | str, workspace_id: str, main_root: str) -> None:
        self._workspace_id = workspace_id
        self._main_root = main_root
        self._found = find_mirror_path(state_dir, workspace_id)
        self.path = _build_mirror_path(state_dir, workspace_id)

    @property
    def lock(self) -> asyncio.Lock:
        """The lock held by whatever makes this mirror or fetches into it: two makes would race
        to rename into place, and two fetches contend for its ref locks."""
        return _LOCK_BY_MIRROR_PATH.setdefault(self.path, asyncio.Lock())

    async def sync(self) -> str:
        """Catch the mirror up with the main checkout, making it first if there's none, and
        return its path. Raises ``TreeFailed`` when the workspace id isn't one path segment, or
        git fails."""
        if self._found is None:
            raise TreeFailed(f"{self._workspace_id!r} can't name a mirror.")
        async with self.lock:
            if not self.path.is_dir():
                await self._create()
            await read_git(self.path, "fetch", "--prune", "--quiet", "origin")
        return str(self.path)

    async def _create(self) -> None:
        try:
            await build_in_place(self.path, self._init)
        except BuildingDirFailed as error:
            raise TreeFailed(
                f"Couldn't make a mirror in {self.path.parent}: {word_os_error(error.error)}"
            ) from error
        except OSError as error:
            raise TreeFailed(
                f"Couldn't make the mirror {self.path}: {word_os_error(error)}"
            ) from error

    async def _init(self, building: Path) -> None:
        await read_git(building, "init", "--bare", "--quiet")
        await read_git(building, "config", "remote.origin.url", self._main_root)
        for refspec in FETCHED:
            await read_git(building, "config", "--add", "remote.origin.fetch", refspec)
        await read_git(building, "config", "gc.auto", "0")
