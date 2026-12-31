import asyncio
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from functools import partial
from pathlib import Path

from orbit.agent.application.ports import (
    Merge,
    Replay,
    Restore,
    SetAside,
    SetupRunners,
    TreeFailed,
)
from orbit.agent.domain.appeals import WORK_REFS
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.coder_tree import (
    merge_plan,
    word_stashes_in_checkout,
    word_unmerged_in_checkout,
)
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.exclude_lines import add_exclude_text, remove_exclude_text
from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.agent.external.confined_files import read_confined, update_confined, write_confined
from orbit.agent.external.git_checkouts import GitCheckouts, confine_checkout_errors, pin_config
from orbit.agent.external.git_mirror import PUBLISHED, PUBLISHED_HEAD, GitMirror
from orbit.agent.external.git_tree import (
    BRANCH,
    IGNORE_HEADER,
    LANDED_REF,
    GitCoderTree,
    Landing,
    abort_rebase,
    catch_up,
    commit_all,
    commit_kept,
    count_stashes,
    find_commit,
    is_dirty,
    land_commit,
    list_untracked,
    merge_without_moving,
    note_kept,
    put_aside,
    read_ancestry,
    read_git,
    read_git_lines,
    read_tip,
    rebase_onto,
    replay_commits,
    restore_commits,
    set_commits_aside,
    set_up_tree,
)

NAME = "coder"
STAMP = Path(".git") / "coder.synced"
EXCLUDE = Path(".git") / "info" / "exclude"
ORIGIN_REFSPEC = "+refs/heads/*:refs/remotes/origin/*"
KEPT_WORK_MESSAGE = "The coder's work, kept by orbit"


class CheckoutCoderTree:
    def __init__(
        self, main: GitCoderTree, mirror: GitMirror, checkouts: GitCheckouts, workspace_id: str
    ) -> None:
        self._root = main.root
        self._workspace_id = workspace_id
        self._main = main
        self._mirror = mirror
        self._checkouts = checkouts
        self.branch = BRANCH
        self._base: str | None = None

    @property
    def setup(self) -> Setup | None:
        return self._main.setup

    @setup.setter
    def setup(self, setup: Setup | None) -> None:
        self._main.setup = setup

    async def prepare(self, keep: bool) -> str:
        self._base = await self._main.fix_base()
        path = await self._ensure()
        env = await pin_config(path)
        if not keep:
            await put_aside(path, env)
        await catch_up(path, await self._clean_base(path, env), str(self._base), env)
        await self._set_up(path)
        return str(path)

    async def set_up(self) -> None:
        path, _ = await self._open()
        await self._set_up(path)

    async def _set_up(self, path: Path) -> None:
        await set_up_tree(
            self.setup,
            path,
            partial(read_stamp, path),
            partial(write_stamp, path),
            self._main.setup_runners,
        )
        await self._publish(path, await pin_config(path))

    async def commit(self, message: str) -> bool:
        path, env = await self._open()
        committed = await commit_all(path, message, env)
        await self._publish(path, env)
        return committed

    async def integrate(self) -> Merge:
        if self._base is None:
            return merge_without_moving("detached")
        path, env = await self._open()
        base = await read_tip(self._root, self._base)
        await self._refresh(path, env)
        coder = await read_git(path, "rev-parse", f"refs/heads/{BRANCH}", env=env)
        step = merge_plan(True, *await read_ancestry(path, coder, base, env))
        match step:
            case "detached" | "merged":
                return merge_without_moving(step)
            case "fast-forward":
                return await self._land(Landing(path, f"refs/heads/{BRANCH}", coder, env))
        merge = await rebase_onto(path, base, self._base, env)
        await self._publish(path, env)
        return merge

    async def land(self, path: str, commit: str) -> Merge:
        self._base = await self._main.fix_base()
        source = Path(path)
        landing = Landing(source, f"+HEAD:{LANDED_REF}", commit, await pin_config(source))
        return note_kept(await self._land(landing))

    async def has_changes(self) -> bool:
        return await is_dirty(*await self._open())

    async def head(self) -> str:
        path, env = await self._open()
        return await read_git(path, "rev-parse", "HEAD", env=env)

    async def base_commit(self) -> str:
        return await self._main.base_commit()

    async def find_work_base(self) -> str:
        path, env = await self._open()
        await self._publish(path, env)
        base = await self._main.base_commit()
        return await read_git(self._root, "merge-base", PUBLISHED_HEAD, base, env=env)

    async def show(self, commits: Sequence[str]) -> str:
        return await self._main.show(commits)

    async def read_patches(self, commits: Sequence[str]) -> list[FilePatch]:
        return await self._main.read_patches(commits)

    async def messages(self, commits: Sequence[str]) -> list[str]:
        return await self._main.messages(commits)

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        return await self._main.landed_since(commit, until)

    async def find_commit_time(self, commit: str) -> datetime | None:
        return await self._main.find_commit_time(commit)

    async def changed_files(self, start: str, end: str) -> list[str]:
        return await self._main.changed_files(start, end)

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        return await self._main.list_commits(start, end)

    async def set_aside(self, start: str, end: str) -> SetAside:
        path, env = await self._open()
        await self._refresh(path, env)
        aside = await set_commits_aside(path, start, end, env)
        await read_git(
            self._root, "fetch", "--quiet", str(path), f"+{aside.ref}:{aside.ref}", env=env
        )
        await self._publish(path, env)
        return aside

    async def replay_aside(self, start: str, end: str) -> Replay:
        path, env = await self._open()
        replay = await replay_commits(path, start, end, env)
        await self._publish(path, env)
        return replay

    async def restore_aside(self, start: str, end: str) -> Restore:
        path, env = await self._open()
        restore = await restore_commits(path, start, end, env)
        await self._publish(path, env)
        return restore

    async def tracked_files(self, commit: str) -> list[str]:
        return await self._main.tracked_files(commit)

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        return await self._main.find_tracked(commit, paths)

    async def read_blob_ids(self, commit: str) -> Mapping[str, str]:
        return await self._main.read_blob_ids(commit)

    async def read_files(self, commit: str, paths: Sequence[str]) -> Mapping[str, str]:
        return await self._main.read_files(commit, paths)

    async def read_blobs(self, commit: str, paths: Collection[str]) -> Mapping[str, str]:
        return await self._main.read_blobs(commit, paths)

    async def read_tracked(self, commit: str, paths: Collection[str]) -> list[TrackedFile]:
        return await self._main.read_tracked(commit, paths)

    async def list_tracked_under(self, commit: str, folders: Collection[str]) -> list[str]:
        return await self._main.list_tracked_under(commit, folders)

    async def read_tracked_under(self, commit: str, folder: str) -> list[TrackedFile]:
        return await self._main.read_tracked_under(commit, folder)

    async def copy(self, commit: str) -> str:
        return await self._main.copy(commit)

    async def drop_copy(self, path: str) -> None:
        await self._main.drop_copy(path)

    async def save_work(self, ref: str) -> str:
        path, env = await self._open()
        commit = await commit_kept(path, KEPT_WORK_MESSAGE, env)
        await read_git(path, "update-ref", ref, commit, env=env)
        refspec = f"+{ref}:{ref}"
        await read_git(self._root, "fetch", "--quiet", str(path), refspec, env=env)
        mirror = Path(await self._mirror.sync())
        async with self._mirror.lock:
            await read_git(mirror, "fetch", "--quiet", str(path), refspec, env=env)
        return commit

    async def list_work_refs(self) -> list[str]:
        mirror = self._mirror.path
        listed = await _list_refs(self._root, WORK_REFS)
        mirrored = await _list_refs(mirror, WORK_REFS) if mirror.is_dir() else []
        return sorted({*listed, *mirrored})

    async def drop_work(self, ref: str) -> None:
        await read_git(self._root, "update-ref", "-d", ref)
        mirror = self._mirror.path
        if not mirror.is_dir():
            return
        async with self._mirror.lock:
            await read_git(mirror, "update-ref", "-d", ref)

    async def copies(self) -> list[str]:
        return await self._main.copies()

    async def untracked(self) -> frozenset[str]:
        return await list_untracked(*await self._open())

    async def ignore(self, paths: Collection[str]) -> None:
        path, _ = await self._open()
        await asyncio.to_thread(ignore_in, path, paths)

    def use_setup(self, setup: Setup | None) -> None:
        self.setup = setup

    def use_setup_runners(self, runners: SetupRunners) -> None:
        self._main.use_setup_runners(runners)

    async def leftovers(self) -> list[str]:
        found = await self._checkouts.find(self._workspace_id, NAME)
        kept = await self._note_work(Path(found)) if found is not None else []
        return [note for note in kept if note] + await self._main.leftovers()

    async def _note_work(self, path: Path) -> list[str | None]:
        env = await pin_config(path)
        stashed = word_stashes_in_checkout(await count_stashes(path, env), str(path))
        return [await self._note_unmerged(path, env), stashed]

    async def _note_unmerged(self, path: Path, env: Mapping[str, str]) -> str | None:
        base = await self._main.find_base_branch()
        if base is None:
            return None
        fetched = await find_commit(path, f"refs/remotes/origin/{base}", env)
        if fetched is None or fetched != await read_tip(self._root, base):
            await self._refresh(path, env)
        count = await read_git(
            path, "rev-list", "--count", f"refs/remotes/origin/{base}..refs/heads/{BRANCH}", env=env
        )
        return word_unmerged_in_checkout(int(count), BRANCH, base, str(path))

    async def _ensure(self) -> Path:
        found = await self._checkouts.find(self._workspace_id, NAME)
        if found is None:
            commit = await self._main.base_commit()
            return Path(await self._checkouts.make(self._workspace_id, commit, NAME, branch=BRANCH))
        path = Path(found)
        await abort_rebase(path, await pin_config(path))
        return path

    async def _clean_base(self, path: Path, env: Mapping[str, str]) -> str:
        if self._base is None or await is_dirty(path, env):
            return ""
        tip = await read_tip(self._root, self._base)
        await self._refresh(path, env)
        return tip

    async def _land(self, landing: Landing) -> Merge:
        merge = await land_commit(self._root, self._base, landing)
        if merge.result == "merged":
            await self._mirror.sync()
        return merge

    async def _publish(self, path: Path, env: Mapping[str, str]) -> None:
        refspecs = (f"+refs/heads/{BRANCH}:{PUBLISHED}", f"+HEAD:{PUBLISHED_HEAD}")
        await read_git(self._root, "fetch", "--quiet", str(path), *refspecs, env=env)

    async def _refresh(self, path: Path, env: Mapping[str, str]) -> None:
        mirror = await self._mirror.sync()
        await read_git(
            path, "fetch", "--quiet", "--no-recurse-submodules", mirror, ORIGIN_REFSPEC, env=env
        )

    async def _open(self) -> tuple[Path, dict[str, str]]:
        found = await self._checkouts.find(self._workspace_id, NAME)
        if found is None:
            raise TreeFailed(f"The coder's checkout of {self._root} isn't there; prepare it first.")
        path = Path(found)
        return path, await pin_config(path)


async def _list_refs(repository: Path, prefix: str) -> list[str]:
    return await read_git_lines(repository, "for-each-ref", "--format=%(refname)", prefix)


def read_stamp(tree: Path) -> str | None:
    """The digest the setup record in the checkout at ``tree`` holds, if any. Raises
    :class:`TreeFailed` when it, or a directory above it, isn't its own, or it can't be read."""
    with confine_checkout_errors(
        tree, STAMP, lambda reason: f"Couldn't read the setup record in {tree / STAMP}: {reason}"
    ):
        return read_confined(tree, STAMP)


def write_stamp(tree: Path, digest: str) -> None:
    """Record ``digest`` as the setup last run in the checkout at ``tree``. Raises
    :class:`TreeFailed` when the record, or a directory above it, isn't its own, or it can't be
    written."""
    with confine_checkout_errors(
        tree, STAMP, lambda reason: f"Couldn't record the setup in {tree / STAMP}: {reason}"
    ):
        write_confined(tree, STAMP, digest)


def ignore_in(tree: Path, paths: Collection[str]) -> None:
    """Add ``paths`` to the exclude file of the checkout at ``tree`` under orbit's header, once
    each. Raises :class:`TreeFailed` when it, or a directory above it, isn't its own, or it can't
    be read or written."""
    with confine_checkout_errors(
        tree, EXCLUDE, lambda reason: f"Couldn't ignore files in {tree / EXCLUDE}: {reason}"
    ):
        add_excludes(tree, EXCLUDE, IGNORE_HEADER, paths)


def add_excludes(root: Path, relative: Path, header: str, paths: Collection[str]) -> None:
    """Add ``paths`` under ``header`` to the exclude file ``relative`` under ``root``, once each,
    making it and its directories if they're missing and leaving it untouched when it holds them
    all. Raises :class:`NotOwnFile` when it, or a directory between it and ``root``, is a symlink
    or isn't what it should be, and :class:`OSError` or :class:`UnicodeDecodeError` when it can't
    be read or written."""
    update_confined(root, relative, partial(add_exclude_text, header=header, paths=paths))


def drop_ignores_in(tree: Path, paths: Collection[str]) -> None:
    """Remove ``paths`` from under orbit's header in the exclude file of the checkout at ``tree``,
    leaving the same paths above it, and the header once nothing is left under it. Raises
    :class:`TreeFailed` as :func:`ignore_in` does."""
    with confine_checkout_errors(
        tree, EXCLUDE, lambda reason: f"Couldn't stop ignoring files in {tree / EXCLUDE}: {reason}"
    ):
        update_confined(
            tree, EXCLUDE, partial(remove_exclude_text, header=IGNORE_HEADER, paths=paths)
        )
