import asyncio
from pathlib import Path

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.mirror_upkeep import ObjectCounts, UpkeepThresholds, is_upkeep_due
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.external.git_tree import read_git
from orbit.agent.external.moved_dirs import BuildingDirFailed, build_in_place
from orbit.tracing import AttributeKey, SpanEventName, current_span
from orbit.wording import word_os_error

MIRRORS_DIR = "mirrors"
FETCHED = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
PUBLISHED = "refs/orbit/coder"
PUBLISHED_HEAD = f"{PUBLISHED}-head"
HELD_WORK_REFS = "refs/orbit/held/"
FETCHED_HELD_WORK = f"+{PUBLISHED}*:{HELD_WORK_REFS}coder*"
SYNCED = (*FETCHED, FETCHED_HELD_WORK)
LOOSE_COUNT = "count"
PACK_COUNT = "packs"
DEFAULT_UPKEEP = UpkeepThresholds()

_LOCK_BY_MIRROR_PATH: dict[Path, asyncio.Lock] = {}


def find_mirror_path(state_dir: Path | str, workspace_id: str) -> Path | None:
    return _build_mirror_path(state_dir, workspace_id) if is_path_segment(workspace_id) else None


def _build_mirror_path(state_dir: Path | str, workspace_id: str) -> Path:
    return Path(state_dir) / MIRRORS_DIR / f"{workspace_id}.git"


def parse_object_counts(text: str) -> ObjectCounts:
    """The loose objects and packs ``git count-objects -v`` printed. Raises ``TreeFailed`` when
    either count is missing or isn't a whole number."""
    fields = dict(line.partition(": ")[::2] for line in text.splitlines())
    loose, packs = fields.get(LOOSE_COUNT, ""), fields.get(PACK_COUNT, "")
    if not (loose.isdigit() and packs.isdigit()):
        raise TreeFailed(f"git count-objects printed no object counts: {text!r}")
    return ObjectCounts(loose=int(loose), packs=int(packs))


class GitMirror:
    def __init__(
        self,
        state_dir: Path | str,
        workspace_id: str,
        main_root: str,
        upkeep: UpkeepThresholds = DEFAULT_UPKEEP,
    ) -> None:
        self._workspace_id = workspace_id
        self._main_root = main_root
        self._upkeep = upkeep
        self._found = find_mirror_path(state_dir, workspace_id)
        self.path = _build_mirror_path(state_dir, workspace_id)

    @property
    def lock(self) -> asyncio.Lock:
        """The lock held by whatever makes this mirror or fetches into it: two makes would race
        to rename into place, and two fetches contend for its ref locks."""
        return _LOCK_BY_MIRROR_PATH.setdefault(self.path, asyncio.Lock())

    async def sync(self) -> str:
        """Catch the mirror up with the main checkout, making it first if there's none, and
        return its path; the commits of held work the coder's checkout published come along, so a
        checkout can be made at them. The fetch is atomic: one that fails leaves every ref as it
        was. Then, still under the lock, it packs the mirror's objects together once they pass its
        upkeep thresholds, dropping none; upkeep that fails is recorded on the current span and
        leaves the sync's result as it was. Raises ``TreeFailed`` when the workspace id isn't one
        path segment, or the fetch fails."""
        if self._found is None:
            raise TreeFailed(f"{self._workspace_id!r} can't name a mirror.")
        async with self.lock:
            if not self.path.is_dir():
                await self._create()
            await read_git(self.path, "fetch", "--prune", "--atomic", "--quiet", "origin", *SYNCED)
            await self._keep_up()
        return str(self.path)

    async def _keep_up(self) -> None:
        try:
            await self._roll_up_when_due()
        except TreeFailed as failed:
            current_span().event(
                SpanEventName.MIRROR_UPKEEP_FAILED, {AttributeKey.ERROR_MESSAGE: str(failed)}
            )

    async def _roll_up_when_due(self) -> None:
        counts = parse_object_counts(await read_git(self.path, "count-objects", "-v"))
        if not is_upkeep_due(counts, self._upkeep):
            return
        await read_git(self.path, "repack", "--geometric=2", "-d", "--quiet")
        await read_git(self.path, "multi-pack-index", "write")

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
