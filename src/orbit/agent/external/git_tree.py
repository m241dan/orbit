import asyncio
import contextlib
import datetime
import hashlib
import io
import posixpath
import shutil
import tempfile
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

from orbit.agent.application.ports import (
    Merge,
    Replay,
    Restore,
    RunSetup,
    SetAside,
    SetupRunners,
    TreeFailed,
)
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.coder_tree import (
    catch_up_plan,
    merge_plan,
    stale_snapshots_note,
    stashed_note,
    unmerged_note,
)
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.spec_folder import TrackedFile, TrackedKind
from orbit.agent.external.git import GitResult, git
from orbit.agent.external.git_patches import PATCH_FLAGS, read_file_patches
from orbit.agent.external.processes import run_process, start_failure
from orbit.agent.external.repository import ORBIT_DIR, find_git_common_dir
from orbit.agent.external.worktree_locks import find_worktree_lock
from orbit.execution.cancelling import shielded
from orbit.wording import word_os_error

BRANCH = "orbit/coder"
STASH_MESSAGE = "orbit: unverified work"
IGNORE_HEADER = "# Created by orbit's verification checks:"
SNAPSHOT_PREFIXES = ("snapshot-", "review-")
COPIES_DIR = "copies"
COPY_PREFIX = "copy-"
LANDED_REF = "refs/orbit/habitat-proposal"
SET_ASIDE_REFS = "refs/orbit/set-aside"


async def run_setup(command: Sequence[str], cwd: Path) -> tuple[bool, str]:
    """Run the setup ``command`` in ``cwd`` and return whether it succeeded, with its combined
    output. Raises ``TreeFailed`` when it can't be started."""
    try:
        returncode, output = await run_process(command, cwd)
    except OSError as error:
        raise TreeFailed(start_failure(command, cwd, error)) from error
    return returncode == 0, output.decode(errors="replace").strip()


async def run_setup_beside_orbit(setup: Setup, path: str) -> str | None:
    ok, output = await run_setup(setup.command, Path(path))
    return None if ok else output


async def mark_beside_orbit(path: str) -> str | None:
    return None


BESIDE_ORBIT = SetupRunners(run_setup_beside_orbit, run_setup_beside_orbit, mark_beside_orbit)


def _hash_setup(setup: Setup, path: Path, mark: str | None) -> str:
    digest = hashlib.sha256(repr(setup.command).encode())
    if mark is not None:
        digest.update(repr(("image", mark)).encode())
    for name in setup.watch:
        file = path / name
        try:
            content = file.read_bytes() if file.is_file() else None
        except OSError as error:
            reason = word_os_error(error)
            raise TreeFailed(f"Couldn't read {file} to check the setup: {reason}") from error
        digest.update(repr((name, content)).encode())
    return digest.hexdigest()


def _make_tree_dir(parent: Path, prefix: str, what: str) -> Path:
    try:
        parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    except OSError as error:
        reason = word_os_error(error)
        raise TreeFailed(f"Couldn't make a {what} directory in {parent}: {reason}") from error


def _tree_dirs(parent: Path, prefixes: tuple[str, ...], what: str) -> set[Path]:
    try:
        if not parent.is_dir():
            return set()
        return {
            path for path in parent.iterdir() if path.is_dir() and path.name.startswith(prefixes)
        }
    except OSError as error:
        raise TreeFailed(f"Couldn't list the {what} in {parent}: {word_os_error(error)}") from error


async def try_git(
    cwd: Path, args: Sequence[str], env: Mapping[str, str] | None, feed: bytes | None = None
) -> GitResult:
    if env is None and feed is None:
        return await git(cwd, *args)
    return await git(cwd, *args, feed=feed, env=env)


def _check_git(result: GitResult, args: Sequence[str]) -> GitResult:
    if not result.ok:
        raise TreeFailed(f"git {args[0]} failed: {result.message}")
    return result


async def read_git(
    cwd: Path, *args: str, feed: bytes | None = None, env: Mapping[str, str] | None = None
) -> str:
    """What ``git args`` prints to stdout in ``cwd``. Raises ``TreeFailed`` with git's message
    when it fails."""
    return _check_git(await try_git(cwd, args, env, feed), args).text


async def read_git_lines(
    cwd: Path, *args: str, feed: bytes | None = None, env: Mapping[str, str] | None = None
) -> list[str]:
    """The lines ``git args`` prints to stdout in ``cwd``, but for blank ones. Raises
    ``TreeFailed`` with git's message when it fails."""
    return _split_lines(_check_git(await try_git(cwd, args, env, feed), args))


def _split_lines(result: GitResult) -> list[str]:
    return [line for line in result.output.decode(errors="replace").splitlines() if line.strip()]


async def try_worktree(root: Path, common_dir: Path | None, *args: str) -> GitResult:
    """The result of ``git worktree args`` in ``root``, whether it failed or not, run one at a
    time per repository under the lock for its shared git directory ``common_dir``, as git fails
    on one while another lists or changes the registered worktrees."""
    if common_dir is None:
        return await git(root, "worktree", *args)
    async with find_worktree_lock(common_dir):
        return await git(root, "worktree", *args)


async def read_worktree_lines(root: Path, common_dir: Path | None, *args: str) -> list[str]:
    """The lines ``git worktree args`` prints to stdout in ``root``, but for blank ones, run one
    at a time as :func:`try_worktree` runs it. Raises ``TreeFailed`` with git's message when it
    fails."""
    result = await try_worktree(root, common_dir, *args)
    return _split_lines(_check_git(result, ("worktree", *args)))


async def answer_git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> GitResult:
    """The result of ``git args`` in ``cwd``, a command that exits 0 or 1 to answer a question.
    Raises ``TreeFailed`` with git's message when it exits otherwise, unable to tell."""
    result = await try_git(cwd, args, env)
    return result if result.status == 1 else _check_git(result, args)


async def list_filter_drivers(cwd: Path, env: Mapping[str, str]) -> list[str]:
    """The names of the filter drivers git's config defines in ``cwd``. Raises ``TreeFailed``
    when git can't tell."""
    result = await answer_git(
        cwd, "config", "--name-only", "-z", "--get-regexp", r"^filter\.", env=env
    )
    keys = (name.removeprefix("filter.") for name in result.text.split("\0") if name)
    return sorted({key.rpartition(".")[0] for key in keys})


async def ask_git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> bool:
    """Whether git answers the question ``git args`` in ``cwd`` with yes, exiting 0, rather than
    no, exiting 1. Raises ``TreeFailed`` with git's message when it exits otherwise, unable to
    tell."""
    return (await answer_git(cwd, *args, env=env)).ok


async def find_commit(cwd: Path, revision: str, env: Mapping[str, str] | None = None) -> str | None:
    """The commit ``revision`` names in the repository at ``cwd``; ``None`` when it names none.
    Raises ``TreeFailed`` with git's message when git can't tell."""
    result = await answer_git(
        cwd, "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}", env=env
    )
    return result.text if result.ok else None


async def find_checked_out(root: Path) -> str | None:
    """The branch the checkout at ``root`` is on; ``None`` on a detached HEAD. Raises
    ``TreeFailed`` with git's message when git can't tell."""
    result = await answer_git(root, "symbolic-ref", "--short", "-q", "HEAD")
    return result.text if result.ok else None


async def read_tip(root: Path, branch: str) -> str:
    return await read_git(root, "rev-parse", f"refs/heads/{branch}")


async def read_ancestry(
    cwd: Path, first: str, second: str, env: Mapping[str, str] | None = None
) -> tuple[bool, bool]:
    first_in_second = await ask_git(cwd, "merge-base", "--is-ancestor", first, second, env=env)
    second_in_first = not first_in_second and await ask_git(
        cwd, "merge-base", "--is-ancestor", second, first, env=env
    )
    return first_in_second, second_in_first


async def is_dirty(path: Path, env: Mapping[str, str] | None = None) -> bool:
    return bool(await read_git(path, "status", "--porcelain", env=env))


async def commit_all(path: Path, message: str, env: Mapping[str, str] | None = None) -> bool:
    """Commit everything in the tree at ``path`` with ``message``; returns whether there was
    anything to commit."""
    await read_git(path, "add", "-A", env=env)
    nothing_staged = ("diff", "--cached", "--quiet", "--no-ext-diff")
    if await ask_git(path, *nothing_staged, env=env):
        return False
    await read_git(path, "commit", "-q", _CLEANUP_KEEPING_HASH_LINES, "-m", message, env=env)
    return True


async def commit_kept(path: Path, message: str, env: Mapping[str, str] | None = None) -> str:
    """Commit the tree at ``path`` as it is, its ``HEAD`` with every change in it, untracked files
    included, through an index of its own, with ``message``; returns the commit, which no branch
    holds, leaving the tree, its index and its branch as they were."""
    try:
        with tempfile.TemporaryDirectory(prefix="orbit-index-") as directory:
            indexed = {**(env or {}), "GIT_INDEX_FILE": str(Path(directory) / "index")}
            await read_git(path, "read-tree", "HEAD", env=indexed)
            await read_git(path, "add", "-A", env=indexed)
            tree = await read_git(path, "write-tree", env=indexed)
            return await read_git(
                path, "commit-tree", tree, "-p", "HEAD", "-m", message, env=indexed
            )
    except OSError as error:
        raise TreeFailed(
            f"Couldn't make an index to commit {path} with: {word_os_error(error)}"
        ) from error


async def list_untracked(path: Path, env: Mapping[str, str] | None = None) -> frozenset[str]:
    listed = await read_git(
        path, "ls-files", "--others", "--exclude-standard", "--directory", env=env
    )
    return frozenset(listed.splitlines())


async def put_aside(path: Path, env: Mapping[str, str] | None = None) -> None:
    if await is_dirty(path, env):
        when = datetime.datetime.now().isoformat(timespec="seconds")
        message = f"{STASH_MESSAGE} ({when})"
        await read_git(path, "stash", "push", "-q", "-u", "-m", message, env=env)


async def count_stashes(cwd: Path, env: Mapping[str, str] | None = None) -> int:
    stashes = await read_git(cwd, "stash", "list", "--format=%s", env=env)
    return sum(STASH_MESSAGE in line for line in stashes.splitlines())


async def note_stashes(cwd: Path, env: Mapping[str, str] | None = None) -> str | None:
    return stashed_note(await count_stashes(cwd, env))


async def catch_up(
    path: Path, base: str, base_name: str, env: Mapping[str, str] | None = None
) -> None:
    ancestry = await read_ancestry(path, base, "HEAD", env) if base else (False, False)
    match catch_up_plan(bool(base), *ancestry):
        case "fast-forward":
            await read_git(path, "merge", "-q", "--ff-only", base, env=env)
        case "rebase":
            _ = await rebase_onto(path, base, base_name, env)


async def set_up_tree(
    setup: Setup | None,
    path: Path,
    read_stamp: Callable[[], str | None],
    write_stamp: Callable[[str], None],
    run: RunSetup | SetupRunners,
) -> None:
    """Run ``setup`` with ``run``, or a set of runners' tree runner, in the tree at ``path``,
    unless the digest ``read_stamp`` gives shows it ran with the same command, watched files and
    image the runners mark, none for a lone runner, then record it with ``write_stamp``. Both are
    called in a thread, and raise ``TreeFailed`` when they can't read or record the digest."""
    if setup is None:
        return
    runners = run if isinstance(run, SetupRunners) else SetupRunners(run, run)
    image = await runners.mark(str(path))
    digest = await asyncio.to_thread(_hash_setup, setup, path, image)
    if await asyncio.to_thread(read_stamp) == digest:
        return
    why = await runners.tree(setup, str(path))
    if why is not None:
        raise TreeFailed(f"Setting up the coder's tree failed: {why}")
    await asyncio.to_thread(write_stamp, digest)


def merge_without_moving(step: Literal["detached", "merged"]) -> Merge:
    if step == "merged":
        return Merge("merged")
    detail = f"There's no branch to merge into (detached HEAD); the work is on {BRANCH}."
    return Merge("detached", detail)


async def advance_branch(root: Path, branch: str, base: str, coder: str, source: str) -> Merge:
    """Move ``branch``, at ``base`` in the repository at ``root``, up to ``coder``: by merging
    ``source`` fast-forward only when the checkout is on ``branch``, ``blocked`` if that fails,
    else by moving the branch only if it's still at ``base``."""
    if await find_checked_out(root) == branch:
        merge = await git(root, "merge", "-q", "--ff-only", source)
        return Merge("merged") if merge.ok else Merge("blocked", merge.message)
    await read_git(root, "update-ref", f"refs/heads/{branch}", coder, base)
    return Merge("merged")


@dataclass(frozen=True)
class Landing:
    source: Path
    refspec: str
    commit: str
    env: Mapping[str, str] | None = None


async def land_commit(root: Path, branch: str | None, landing: Landing) -> Merge:
    if branch is None:
        return merge_without_moving("detached")
    await read_git(root, "fetch", "--quiet", str(landing.source), landing.refspec, env=landing.env)
    base = await read_tip(root, branch)
    commit = landing.commit
    match merge_plan(True, *await read_ancestry(root, commit, base)):
        case "merged":
            return Merge("merged")
        case "fast-forward":
            return await advance_branch(root, branch, base, commit, commit)
    return Merge("blocked", f"{branch} has moved on since {commit[:12]} was made from it.")


def note_kept(merge: Merge) -> Merge:
    if merge.result == "merged":
        return merge
    return Merge(merge.result, f"{merge.detail} The commit waits on {LANDED_REF}.".lstrip())


async def rebase_onto(
    path: Path, base: str, base_name: str, env: Mapping[str, str] | None = None
) -> Merge:
    """Replay the work of the tree at ``path`` onto ``base``; a conflict leaves it as it was.
    Raises ``TreeFailed`` with git's own message when the rebase fails without one."""
    try:
        rebase = await try_git(path, ("rebase", "-q", base), env)
        if rebase.ok:
            return Merge("rebased")
        conflicts = await read_git(path, "diff", "--name-only", "--diff-filter=U", env=env)
    finally:
        await _abort_rebase_shielded(path, env)
    if not conflicts:
        raise TreeFailed(f"git rebase failed: {rebase.message}")
    files = ", ".join(conflicts.splitlines())
    return Merge("conflict", f"The work on {BRANCH} conflicts with {base_name}: {files}.")


async def set_commits_aside(
    path: Path, start: str, end: str, env: Mapping[str, str] | None = None
) -> SetAside:
    """Take the commits after ``start`` up to ``end`` off the tree at ``path``, its tip kept
    under :data:`SET_ASIDE_REFS`, replaying those after ``end`` onto ``start``, or taking them
    off too if they don't replay cleanly."""
    tip = await read_git(path, "rev-parse", "HEAD", env=env)
    ref = f"{SET_ASIDE_REFS}/{tip}"
    await read_git(path, "update-ref", ref, tip, env=env)
    return SetAside(ref, await _replay_onto(path, start, end, env))


async def _replay_onto(path: Path, start: str, end: str, env: Mapping[str, str] | None) -> Replay:
    try:
        rebase = await try_git(path, ("rebase", "-q", "--onto", start, end), env)
    finally:
        await _abort_rebase_shielded(path, env)
    if rebase.ok:
        return "replayed"
    await read_git(path, "reset", "-q", "--hard", start, env=env)
    return "dropped"


async def replay_commits(
    path: Path, start: str, end: str, env: Mapping[str, str] | None = None
) -> Replay:
    """Replay the commits after ``start`` up to ``end`` onto the tree at ``path``'s ``HEAD``, a
    commit each, kept even if it comes out empty; if they don't replay cleanly, the tree is left
    as it was."""
    try:
        pick = await try_git(
            path, ("cherry-pick", "--keep-redundant-commits", f"{start}..{end}"), env
        )
    finally:
        await shielded(asyncio.ensure_future(_try_abort_pick(path, env)))
    return "replayed" if pick.ok else "dropped"


async def restore_commits(
    path: Path, start: str, end: str, env: Mapping[str, str] | None = None
) -> Restore:
    """Bring the commits after ``start`` up to ``end`` back onto the tree at ``path``'s ``HEAD``:
    replayed if they replay cleanly, or else their changes applied by a three-way merge, not
    committed, any conflicts marked in the files; or, if git can't apply them either, the tree
    left as it was. Raises ``TreeFailed`` with git's message when git can't tell their changes."""
    if await replay_commits(path, start, end, env) == "replayed":
        return "replayed"
    shown = ("diff", "--binary", "--full-index", "--no-color", "--no-ext-diff", "--no-textconv")
    prefixes = ("--src-prefix=a/", "--dst-prefix=b/", start, end)
    patch = _check_git(await try_git(path, (*shown, *prefixes), env), shown).output
    apply = await try_git(path, ("apply", "--3way", "--allow-empty"), env, patch)
    if apply.ok:
        return "applied"
    conflicts = await read_git(path, "diff", "--name-only", "--diff-filter=U", env=env)
    return "applied" if conflicts else "refused"


async def _try_abort_pick(path: Path, env: Mapping[str, str] | None) -> None:
    await try_git(path, ("cherry-pick", "--abort"), env)


async def _abort_rebase_shielded(path: Path, env: Mapping[str, str] | None) -> None:
    await shielded(asyncio.ensure_future(_try_abort_rebase(path, env)))


async def _try_abort_rebase(path: Path, env: Mapping[str, str] | None) -> None:
    with contextlib.suppress(TreeFailed):
        await abort_rebase(path, env)


async def abort_rebase(path: Path, env: Mapping[str, str] | None = None) -> None:
    states = await read_git(
        path, "rev-parse", "--git-path", "rebase-merge", "--git-path", "rebase-apply", env=env
    )
    for state in states.splitlines():
        if await asyncio.to_thread((path / state).exists):
            await read_git(path, "rebase", "--abort", env=env)
            return


class GitCoderTree:
    def __init__(self, root: str, setup: Setup | None = None) -> None:
        self._root = Path(root)
        self.setup = setup
        self.setup_runners = BESIDE_ORBIT
        self._started = False
        self._base: str | None = None
        self._copies: set[Path] = set()
        self._common: Path | None = None

    @property
    def root(self) -> Path:
        return self._root

    async def fix_base(self) -> str | None:
        """The base branch: the one the main checkout is on the first time this is asked, kept
        from then on; ``None`` on a detached HEAD.

        Raises ``TreeFailed`` with git's message when git can't tell.
        """
        if not self._started:
            self._base = await find_checked_out(self._root)
            self._started = True
        return self._base

    async def base_commit(self) -> str:
        return await read_git(self._root, "rev-parse", await self._base_ref())

    async def show(self, commits: Sequence[str]) -> str:
        return await read_git(self._root, "show", "--stat", "--patch", "--format=medium", *commits)

    async def read_patches(self, commits: Sequence[str]) -> list[FilePatch]:
        if not commits:
            return []
        args = ("show", *PATCH_FLAGS, *commits)
        shown = _check_git(await try_git(self._root, args, None), args).output
        return read_file_patches(shown.decode(errors="replace"))

    async def messages(self, commits: Sequence[str]) -> list[str]:
        if not commits:
            return []
        listed = await read_git(self._root, "show", "--no-patch", "-z", "--format=%B", *commits)
        return [message.strip() for message in listed.split("\0")[:-1]]

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        end = until if until is not None else await self._base_ref()
        listed = await read_git(self._root, "log", "--format=%s", "--reverse", f"{commit}..{end}")
        return listed.splitlines()

    async def find_commit_time(self, commit: str) -> datetime.datetime | None:
        found = await find_commit(self._root, commit)
        if found is None:
            return None
        seconds = await read_git(self._root, "show", "--no-patch", "--format=%ct", found)
        return datetime.datetime.fromtimestamp(int(seconds), datetime.UTC)

    async def changed_files(self, start: str, end: str) -> list[str]:
        listed = await read_git(
            self._root,
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            "--no-relative",
            "--ignore-submodules=none",
            f"{start}...{end}",
        )
        return [path for path in listed.split("\0") if path]

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        listed = await read_git(self._root, "log", "--format=%H %s", "--reverse", f"{start}..{end}")
        return [_listed_commit(line) for line in listed.splitlines()]

    async def tracked_files(self, commit: str) -> list[str]:
        listed = await read_git(
            self._root, "ls-tree", "-r", "--full-tree", "--name-only", "-z", commit
        )
        return [path for path in listed.split("\0") if path]

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        asked = sorted({path for path in paths if _is_git_path(path)})
        starts = range(0, len(asked), _PATHS_PER_LISTING)
        listed = [
            await self._list_entries(commit, asked[at : at + _PATHS_PER_LISTING]) for at in starts
        ]
        return frozenset(path for entries in listed for path in entries)

    async def _list_entries(self, commit: str, paths: Sequence[str]) -> list[str]:
        listed = await read_git(
            self._root, "ls-tree", "--full-tree", "-z", commit, "--", *paths, env=_LITERAL_PATHS
        )
        entries = (entry.split("\t", 1) for entry in listed.split("\0") if entry)
        return [path for info, path in entries if info.split()[1] != "tree"]

    async def list_tracked_under(self, commit: str, folders: Collection[str]) -> list[str]:
        asked = sorted({folder for folder in folders if _is_git_path(folder)})
        if not asked:
            return []
        listed = await read_git(
            self._root,
            "ls-tree",
            "-r",
            "--full-tree",
            "--name-only",
            "-z",
            commit,
            "--",
            *asked,
            env=_LITERAL_PATHS,
        )
        return [path for path in listed.split("\0") if path]

    async def read_tracked_under(self, commit: str, folder: str) -> list[TrackedFile]:
        listed = await read_git(
            self._root,
            "ls-tree",
            "-r",
            "--full-tree",
            "-z",
            commit,
            "--",
            folder,
            env=_LITERAL_PATHS,
        )
        blobs = _parse_blobs(listed)
        printed = await self._read_blob_batch(blobs)
        return [
            TrackedFile(blob.path, blob.kind, _read_blob_bytes(printed, f"{commit}:{blob.path}"))
            for blob in blobs
        ]

    async def read_blobs(self, commit: str, paths: Collection[str]) -> dict[str, str]:
        blobs = await self._list_asked_blobs(commit, paths)
        printed = await self._read_blob_batch(blobs)
        return {blob.path: _read_blob(printed, f"{commit}:{blob.path}").strip() for blob in blobs}

    async def read_tracked(self, commit: str, paths: Collection[str]) -> list[TrackedFile]:
        blobs = await self._list_asked_blobs(commit, paths)
        printed = await self._read_blob_batch(blobs)
        return [
            TrackedFile(blob.path, blob.kind, _read_blob_bytes(printed, f"{commit}:{blob.path}"))
            for blob in blobs
        ]

    async def _list_asked_blobs(self, commit: str, paths: Collection[str]) -> list[_TreeEntry]:
        asked = sorted({path for path in paths if _is_git_path(path)})
        starts = range(0, len(asked), _PATHS_PER_LISTING)
        return [
            blob
            for at in starts
            for blob in await self._list_blobs(commit, asked[at : at + _PATHS_PER_LISTING])
        ]

    async def _list_blobs(self, commit: str, paths: Sequence[str]) -> list[_TreeEntry]:
        listed = await read_git(
            self._root, "ls-tree", "--full-tree", "-z", commit, "--", *paths, env=_LITERAL_PATHS
        )
        return _parse_blobs(listed)

    async def _read_blob_batch(self, blobs: Sequence[_TreeEntry]) -> BinaryIO:
        feed = "".join(f"{blob.object_id}\n" for blob in blobs).encode()
        args = ("cat-file", "--batch")
        return io.BytesIO(_check_git(await try_git(self._root, args, None, feed), args).output)

    async def is_ancestor(self, commit: str, descendant: str) -> bool:
        return await ask_git(self._root, "merge-base", "--is-ancestor", commit, descendant)

    async def read_blob_ids(self, commit: str) -> dict[str, str]:
        listed = await read_git(self._root, "ls-tree", "-r", "--full-tree", "-z", commit)
        entries = (entry.split("\t", 1) for entry in listed.split("\0") if entry)
        return {path: info.split()[2] for info, path in entries}

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        _refuse_line_breaks(paths)
        names = [f"{commit}:{path}" for path in paths]
        feed = "".join(f"{name}\n" for name in names).encode()
        args = ("cat-file", "--batch")
        result = _check_git(await try_git(self._root, args, None, feed), args)
        printed = io.BytesIO(result.output)
        return {
            path: _read_blob(printed, name).strip() for path, name in zip(paths, names, strict=True)
        }

    async def copy(self, commit: str) -> str:
        sha = await self._sha(commit)
        path = await self._new_tree_dir(
            await self._copies_dir(), f"{COPY_PREFIX}{sha[:12]}-", "copy"
        )
        self._copies.add(path)
        try:
            await self._run_worktree("add", "-q", "--detach", str(path), sha)
            await self._set_up_copy(path)
        except BaseException:
            await self._discard_copy(path)
            raise
        return str(path)

    async def drop_copy(self, path: str) -> None:
        await self._run_worktree("remove", "--force", "--force", path)
        self._copies.discard(Path(path))

    async def copies(self) -> list[str]:
        found = await asyncio.to_thread(
            _tree_dirs, await self._copies_dir(), (COPY_PREFIX,), "copies"
        )
        return sorted(str(path) for path in found - self._copies)

    async def _sha(self, commit: str) -> str:
        sha = await find_commit(self._root, commit)
        if sha is None:
            raise TreeFailed(f"{commit!r} names no commit")
        return sha

    async def _set_up_copy(self, path: Path) -> None:
        if self.setup is None:
            return
        why = await self.setup_runners.copy(self.setup, str(path))
        if why is not None:
            raise TreeFailed(f"Setting up the copy at {path} failed: {why}")

    async def _new_tree_dir(self, parent: Path, prefix: str, what: str) -> Path:
        """A new directory in ``parent`` whose name starts with ``prefix``; when cancelled, the
        one the thread goes on to make is removed before the cancellation is raised."""
        making = asyncio.ensure_future(asyncio.to_thread(_make_tree_dir, parent, prefix, what))
        try:
            return await shielded(making)
        except asyncio.CancelledError:
            with contextlib.suppress(TreeFailed):
                await asyncio.to_thread(shutil.rmtree, making.result(), ignore_errors=True)
            raise

    async def _discard_copy(self, path: Path) -> None:
        """Remove the half-made copy at ``path``, even locked as a killed ``git worktree add``
        leaves it, ignoring failures so the error that stopped it is the one raised."""
        try:
            with contextlib.suppress(TreeFailed):
                await self._try_worktree("remove", "--force", "--force", str(path))
            await asyncio.to_thread(shutil.rmtree, path, ignore_errors=True)
        finally:
            self._copies.discard(path)

    def use_setup_runners(self, runners: SetupRunners) -> None:
        self.setup_runners = runners

    async def leftovers(self) -> list[str]:
        notes = [
            await self._unmerged(),
            await note_stashes(self._root),
            await self.note_stale_snapshots(),
        ]
        return [note for note in notes if note]

    async def _unmerged(self) -> str | None:
        base = await self.find_base_branch()
        if base is None or not await self._exists(BRANCH):
            return None
        count = await read_git(
            self._root, "rev-list", "--count", f"refs/heads/{base}..refs/heads/{BRANCH}"
        )
        return unmerged_note(int(count), BRANCH, base)

    async def note_stale_snapshots(self) -> str | None:
        snapshots = await asyncio.to_thread(
            _tree_dirs, await self._snapshots_dir(), SNAPSHOT_PREFIXES, "snapshots"
        )
        return stale_snapshots_note(len(snapshots))

    async def _run_worktree(self, *args: str) -> str:
        return _check_git(await self._try_worktree(*args), ("worktree", *args)).text

    async def _try_worktree(self, *args: str) -> GitResult:
        return await try_worktree(self._root, await self._common_dir(), *args)

    async def _common_dir(self) -> Path:
        if self._common is None:
            common = await find_git_common_dir(str(self._root))
            if common is None:
                raise TreeFailed(f"{self._root} isn't in a git repository, or git can't be run.")
            self._common = Path(common)
        return self._common

    async def _snapshots_dir(self) -> Path:
        return await self._common_dir() / ORBIT_DIR

    async def _copies_dir(self) -> Path:
        return await self._snapshots_dir() / COPIES_DIR

    async def find_base_branch(self) -> str | None:
        return self._base if self._started else await find_checked_out(self._root)

    async def _base_ref(self) -> str:
        base = await self.find_base_branch()
        return f"refs/heads/{base}" if base else "HEAD"

    async def _exists(self, branch: str) -> bool:
        return await ask_git(self._root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}")


def _listed_commit(line: str) -> Commit:
    commit_id, _, subject = line.partition(" ")
    return Commit(commit_id, subject)


_LITERAL_PATHS = {"GIT_LITERAL_PATHSPECS": "1"}

_PATHS_PER_LISTING = 500

_CLEANUP_KEEPING_HASH_LINES = "--cleanup=whitespace"


def _is_git_path(path: str) -> bool:
    return (
        "\0" not in path
        and posixpath.normpath(path) == path
        and path.split("/")[0] not in {"", ".", ".."}
    )


def _refuse_line_breaks(paths: Sequence[str]) -> None:
    broken = next((path for path in paths if "\n" in path or "\r" in path), None)
    if broken is not None:
        raise TreeFailed(f"git cat-file can't read {broken!r}: its name holds a line break")


def _read_blob(printed: BinaryIO, name: str) -> str:
    return _read_blob_bytes(printed, name).decode(errors="replace")


def _read_blob_bytes(printed: BinaryIO, name: str) -> bytes:
    header = printed.readline().rstrip(b"\n").decode(errors="replace")
    match header.split(" "):
        case [_, "blob", size] if size.isdigit():
            content = printed.read(int(size))
            printed.read(1)
            return content
    raise TreeFailed(f"git cat-file failed to read {name}: {header or 'nothing printed'}")


_TRACKED_KINDS: Mapping[str, TrackedKind] = {
    "100644": "file",
    "100755": "executable",
    "120000": "symlink",
}


@dataclass(frozen=True)
class _TreeEntry:
    path: str
    kind: TrackedKind
    object_id: str


def _parse_blobs(listed: str) -> list[_TreeEntry]:
    entries = [_parse_entry(entry) for entry in listed.split("\0") if entry]
    return [entry for entry in entries if entry is not None]


def _parse_entry(entry: str) -> _TreeEntry | None:
    info, path = entry.split("\t", 1)
    mode, _, object_id = info.split()
    kind = _TRACKED_KINDS.get(mode)
    return None if kind is None else _TreeEntry(path, kind, object_id)
