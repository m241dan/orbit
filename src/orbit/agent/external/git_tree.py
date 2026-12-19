"""The coder's git worktree: where agents work, apart from the user's checkout.

It lives inside the repository's git directory (``.git/orbit/coder``), on the branch
``orbit/coder``, so the main checkout never sees it. Its commits are merged into the branch
that was checked out when orbit started, fast-forward only. Work is never deleted: changes
left behind are stashed, and commits that can't be merged stay on ``orbit/coder``, but for
those set aside, as a landing refused takes its commits off it, which stay under
``refs/orbit/set-aside/<commit>``.
"""

import asyncio
import contextlib
import datetime
import hashlib
import io
import os
import posixpath
import shutil
import tempfile
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import BinaryIO, Literal

from orbit.agent.application.ports import (
    CopyChanges,
    Merge,
    Replay,
    Restore,
    SetAside,
    TreeFailed,
)
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.coder_tree import (
    MergeStep,
    catch_up_plan,
    merge_plan,
    stale_snapshots_note,
    stashed_note,
    unmerged_note,
)
from orbit.agent.domain.commits import Commit
from orbit.agent.external.confined_files import NotOwnFile, read_confined
from orbit.agent.external.git import GitResult, git
from orbit.agent.external.git_excludes import ExcludeFailed, add_excludes
from orbit.agent.external.pinned_config import write_pinned_env
from orbit.agent.external.processes import run_process, start_failure
from orbit.agent.external.repository import ORBIT_DIR, find_git_common_dir
from orbit.agent.external.whole_files import write_whole
from orbit.agent.external.worktree_locks import find_worktree_lock
from orbit.execution.cancelling import shielded

BRANCH = "orbit/coder"
STASH_MESSAGE = "orbit: unverified work"
IGNORE_HEADER = "# Created by orbit's verification checks:"
# Snapshot directories in ``.git/orbit``: ``snapshot-…`` now, ``review-…`` from older versions.
SNAPSHOT_PREFIXES = ("snapshot-", "review-")
COPIES_DIR = "copies"
"""The folder in ``.git/orbit`` the copies are made in."""
COPY_PREFIX = "copy-"
LANDED_REF = "refs/orbit/habitat-proposal"
"""The ref, in the main repository, a checkout's commit landed by ``land`` is kept under."""
SET_ASIDE_REFS = "refs/orbit/set-aside"
"""Where the tip of a branch whose commits were set aside is kept, under its commit's id."""
NO_CHECKOUT_LANDINGS = "The coder's worktree lands no checkout's commits; habitats land those."


async def run_setup(command: Sequence[str], cwd: Path) -> tuple[bool, str]:
    """Run the setup ``command`` in ``cwd``; returns whether it succeeded and its combined
    output.

    Raises ``TreeFailed`` when it can't be started, such as in a directory that isn't there.
    """
    try:
        returncode, output = await run_process(command, cwd)
    except OSError as error:
        raise TreeFailed(start_failure(command, cwd, error)) from error
    return returncode == 0, output.decode(errors="replace").strip()


def _fingerprint(setup: Setup, path: Path) -> str:
    """A digest of ``setup``'s command and its watched files in ``path``, missing ones included."""
    digest = hashlib.sha256(repr(setup.command).encode())
    for name in setup.watch:
        file = path / name
        try:
            content = file.read_bytes() if file.is_file() else None
        except OSError as error:
            raise TreeFailed(f"Couldn't read {file} to check the setup: {error}") from error
        digest.update(repr((name, content)).encode())
    return digest.hexdigest()


def _read_stamp(stamp: Path) -> str | None:
    """The digest ``stamp`` records; ``None`` when there isn't one, so the setup runs.

    Raises ``TreeFailed`` when it's there but can't be read.
    """
    try:
        return stamp.read_text()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise TreeFailed(f"Couldn't read the setup record in {stamp}: {error}") from error


def _write_stamp(stamp: Path, digest: str) -> None:
    """Record ``digest`` in ``stamp``.

    Raises ``TreeFailed`` when it can't be written.
    """
    try:
        write_whole(stamp, digest)
    except OSError as error:
        raise TreeFailed(f"Couldn't record the setup in {stamp}: {error}") from error


def add_ignores(exclude: Path, paths: Collection[str]) -> None:
    """Add ``paths`` to the git exclude file ``exclude`` under orbit's header, once each.

    Raises ``TreeFailed`` when the file can't be read or written.
    """
    try:
        add_excludes(exclude, IGNORE_HEADER, paths)
    except ExcludeFailed as error:
        raise TreeFailed(f"Couldn't ignore files in {exclude}: {error}") from error


def _make_tree_dir(parent: Path, prefix: str, what: str) -> Path:
    """A new, empty directory in ``parent`` for a ``what``, whose name starts with ``prefix``,
    named so it can't collide with any other, from this process or another.

    Raises ``TreeFailed`` when it can't be made.
    """
    try:
        parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    except OSError as error:
        raise TreeFailed(f"Couldn't make a {what} directory in {parent}: {error}") from error


def _tree_dirs(parent: Path, prefixes: tuple[str, ...], what: str) -> set[Path]:
    """The ``what`` directories in ``parent``, whose names start with one of ``prefixes``, by
    whoever made them; none when it's missing.

    Raises ``TreeFailed`` when ``parent`` can't be listed.
    """
    try:
        if not parent.is_dir():
            return set()
        return {
            path for path in parent.iterdir() if path.is_dir() and path.name.startswith(prefixes)
        }
    except OSError as error:
        raise TreeFailed(f"Couldn't list the {what} in {parent}: {error}") from error


# Work in a tree: the coder's worktree, or a shared checkout, whose git runs with ``env``.


async def try_git(
    cwd: Path, args: Sequence[str], env: Mapping[str, str] | None, feed: bytes | None = None
) -> GitResult:
    """The raw result of ``git args`` in ``cwd``, reading ``feed``, if given, with the
    variables in ``env``, if given, set over orbit's own environment, whether it failed or
    not."""
    if env is None and feed is None:  # Many tests stand in a ``git`` that takes no keywords.
        return await git(cwd, *args)
    return await git(cwd, *args, feed=feed, env=env)


def _check_git(result: GitResult, args: Sequence[str]) -> GitResult:
    """``result``, the result of ``git args``, when it succeeded.

    Raises ``TreeFailed`` with git's message when it failed.
    """
    if not result.ok:
        raise TreeFailed(f"git {args[0]} failed: {result.message}")
    return result


async def read_git(
    cwd: Path, *args: str, feed: bytes | None = None, env: Mapping[str, str] | None = None
) -> str:
    """What ``git args`` prints to stdout in ``cwd``, reading ``feed``, if given, with the
    variables in ``env``, if given.

    Raises ``TreeFailed`` with git's message when it fails.
    """
    return _check_git(await try_git(cwd, args, env, feed), args).text


async def read_git_lines(
    cwd: Path, *args: str, feed: bytes | None = None, env: Mapping[str, str] | None = None
) -> list[str]:
    """The lines ``git args`` prints to stdout in ``cwd``, reading ``feed``, if given, with the
    variables in ``env``, if given, but for blank ones.

    Raises ``TreeFailed`` with git's message when it fails.
    """
    return _split_lines(_check_git(await try_git(cwd, args, env, feed), args))


def _split_lines(result: GitResult) -> list[str]:
    """The lines ``result`` printed to stdout, but for blank ones."""
    return [line for line in result.output.decode(errors="replace").splitlines() if line.strip()]


async def try_worktree(root: Path, common_dir: Path | None, *args: str) -> GitResult:
    """The result of ``git worktree args`` in ``root``, whether it failed or not, run one at a
    time per repository under the lock for its shared git directory ``common_dir``, as git
    fails on one while another lists or changes the registered worktrees; unlocked when
    there's no ``common_dir``, so git fails and says why."""
    if common_dir is None:
        return await git(root, "worktree", *args)
    async with find_worktree_lock(common_dir):
        return await git(root, "worktree", *args)


async def read_worktree_lines(root: Path, common_dir: Path | None, *args: str) -> list[str]:
    """The lines ``git worktree args`` prints to stdout in ``root``, but for blank ones, run as
    :func:`try_worktree` runs it.

    Raises ``TreeFailed`` with git's message when it fails.
    """
    result = await try_worktree(root, common_dir, *args)
    return _split_lines(_check_git(result, ("worktree", *args)))


async def answer_git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> GitResult:
    """The result of ``git args`` in ``cwd``, a command that exits 0 or 1 to answer a question.

    Raises ``TreeFailed`` with git's message when it exits otherwise, unable to tell.
    """
    result = await try_git(cwd, args, env)
    return result if result.status == 1 else _check_git(result, args)


async def list_filter_drivers(cwd: Path, env: Mapping[str, str]) -> list[str]:
    """The names of the filter drivers git's config defines in ``cwd``, git running with the
    environment variables in ``env``.

    Raises ``TreeFailed`` when git can't tell.
    """
    result = await answer_git(
        cwd, "config", "--name-only", "-z", "--get-regexp", r"^filter\.", env=env
    )
    keys = (name.removeprefix("filter.") for name in result.text.split("\0") if name)
    return sorted({key.rpartition(".")[0] for key in keys})


async def ask_git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> bool:
    """Git's answer to the yes-or-no question ``git args`` in ``cwd``: exit 0 for yes, 1 for
    no.

    Raises ``TreeFailed`` with git's message when it exits otherwise, unable to tell.
    """
    return (await answer_git(cwd, *args, env=env)).ok


async def find_commit(cwd: Path, revision: str, env: Mapping[str, str] | None = None) -> str | None:
    """The commit ``revision`` names in the repository at ``cwd``, with the variables in
    ``env``, if given; ``None`` when it names none, as for a missing ref.

    Raises ``TreeFailed`` with git's message when git can't tell.
    """
    result = await answer_git(
        cwd, "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}", env=env
    )
    return result.text if result.ok else None


async def find_checked_out(root: Path) -> str | None:
    """The branch the checkout at ``root`` is on; ``None`` on a detached HEAD.

    Raises ``TreeFailed`` with git's message when git can't tell.
    """
    result = await answer_git(root, "symbolic-ref", "--short", "-q", "HEAD")
    return result.text if result.ok else None


async def read_tip(root: Path, branch: str) -> str:
    """The latest commit on ``branch`` in the repository at ``root``."""
    return await read_git(root, "rev-parse", f"refs/heads/{branch}")


async def read_ancestry(
    cwd: Path, first: str, second: str, env: Mapping[str, str] | None = None
) -> tuple[bool, bool]:
    """Whether ``first`` is an ancestor of ``second``, then whether ``second`` is of
    ``first``, asked only when it isn't, as the merge rules need no more."""
    first_in_second = await ask_git(cwd, "merge-base", "--is-ancestor", first, second, env=env)
    second_in_first = not first_in_second and await ask_git(
        cwd, "merge-base", "--is-ancestor", second, first, env=env
    )
    return first_in_second, second_in_first


async def is_dirty(path: Path, env: Mapping[str, str] | None = None) -> bool:
    """Whether the tree at ``path`` has changes not committed, untracked files included."""
    return bool(await read_git(path, "status", "--porcelain", env=env))


async def commit_all(path: Path, message: str, env: Mapping[str, str] | None = None) -> bool:
    """Commit everything in the tree at ``path`` with ``message``; returns whether there was
    anything to commit."""
    await read_git(path, "add", "-A", env=env)
    # No external diff: one could fail, or claim a change, and it isn't orbit's to run.
    staged = ("diff", "--cached", "--quiet", "--no-ext-diff")
    if await ask_git(path, *staged, env=env):  # Yes: nothing is staged.
        return False
    # Only whitespace, whatever ``commit.cleanup`` says, so ``#`` lines in a prompt stay
    # and ``has_commit_of`` finds the commit by its body.
    await read_git(path, "commit", "-q", "--cleanup=whitespace", "-m", message, env=env)
    return True


async def list_untracked(path: Path, env: Mapping[str, str] | None = None) -> frozenset[str]:
    """The files in the tree at ``path`` git neither tracks nor ignores, a new directory as
    one entry."""
    listed = await read_git(
        path, "ls-files", "--others", "--exclude-standard", "--directory", env=env
    )
    return frozenset(listed.splitlines())


async def put_aside(path: Path, env: Mapping[str, str] | None = None) -> None:
    """Stash the changes in the tree at ``path``, untracked files included, if it has any."""
    if await is_dirty(path, env):
        when = datetime.datetime.now().isoformat(timespec="seconds")
        message = f"{STASH_MESSAGE} ({when})"
        await read_git(path, "stash", "push", "-q", "-u", "-m", message, env=env)


async def count_stashes(cwd: Path, env: Mapping[str, str] | None = None) -> int:
    """The number of stashes of unverified work in the repository at ``cwd``."""
    stashes = await read_git(cwd, "stash", "list", "--format=%s", env=env)
    return sum(STASH_MESSAGE in line for line in stashes.splitlines())


async def note_stashes(cwd: Path, env: Mapping[str, str] | None = None) -> str | None:
    """The note on the stashes of unverified work in the repository at ``cwd``; none for
    none."""
    return stashed_note(await count_stashes(cwd, env))


async def catch_up(
    path: Path, base: str, base_name: str, env: Mapping[str, str] | None = None
) -> None:
    """Bring the tree at ``path`` up to ``base``, the tip of the branch ``base_name``; not at
    all when ``base`` is empty."""
    ancestry = await read_ancestry(path, base, "HEAD", env) if base else (False, False)
    match catch_up_plan(bool(base), *ancestry):
        case "fast-forward":
            await read_git(path, "merge", "-q", "--ff-only", base, env=env)
        case "rebase":
            # A conflict leaves the work as it was, for integrate to report once it's verified.
            _ = await rebase_onto(path, base, base_name, env)


async def set_up_tree(
    setup: Setup | None,
    path: Path,
    read_stamp: Callable[[], str | None],
    write_stamp: Callable[[str], None],
) -> None:
    """Run ``setup``, if there is one, in the tree at ``path``, unless the digest
    ``read_stamp`` gives says it ran with the same command and watched files; then record it
    with ``write_stamp``. Each is called in a thread, and raises ``TreeFailed`` when it can't
    read or record the digest."""
    if setup is None:
        return
    digest = await asyncio.to_thread(_fingerprint, setup, path)
    if await asyncio.to_thread(read_stamp) == digest:
        return
    ok, output = await run_setup(setup.command, path)
    if not ok:
        raise TreeFailed(f"Setting up the coder's tree failed: {output}")
    await asyncio.to_thread(write_stamp, digest)


def merge_without_moving(step: Literal["detached", "merged"]) -> Merge:
    """The merge of a ``step`` that moves nothing: no base branch, or one that has the work."""
    if step == "merged":
        return Merge("merged")
    detail = f"There's no branch to merge into (detached HEAD); the work is on {BRANCH}."
    return Merge("detached", detail)


async def advance_branch(root: Path, branch: str, base: str, coder: str, source: str) -> Merge:
    """Move ``branch``, at ``base`` in the repository at ``root``, up to ``coder``: by merging
    ``source`` fast-forward only in the checkout when it's on ``branch``, ``blocked`` if that
    fails, else by moving the branch, only if nobody else has."""
    if await find_checked_out(root) == branch:
        merge = await git(root, "merge", "-q", "--ff-only", source)
        return Merge("merged") if merge.ok else Merge("blocked", merge.message)
    await read_git(root, "update-ref", f"refs/heads/{branch}", coder, base)
    return Merge("merged")


@dataclass(frozen=True)
class Landing:
    """A commit to land: ``commit``, fetched from the repository at ``source`` by ``refspec``,
    git there running with ``env``."""

    source: Path
    refspec: str
    commit: str
    env: Mapping[str, str] | None = None


async def land_commit(root: Path, branch: str | None, landing: Landing) -> Merge:
    """Fetch ``landing``'s commit into the repository at ``root`` and move ``branch`` up to it
    as :func:`advance_branch` does, if it's a fast-forward from the branch's tip; ``blocked``
    when the branch has moved past where the commit starts, ``detached`` without a branch."""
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
    """``merge``, of a commit landed under :data:`LANDED_REF`, saying where the commit waits
    unless it merged."""
    if merge.result == "merged":
        return merge
    return Merge(merge.result, f"{merge.detail} The commit waits on {LANDED_REF}.".lstrip())


async def read_tree_changes(
    path: Path, base: str, env: Mapping[str, str] | None = None
) -> CopyChanges:
    """The files the tree at ``path`` changed since the commit its ``HEAD`` shares with
    ``base``, committed or not, untracked ones included, by path, each one's text, or none for
    one deleted; and that commit.

    Raises ``TreeFailed`` when git fails, or a changed file isn't a regular file of the tree's
    own or isn't UTF-8 text.
    """
    start = await read_git(path, "merge-base", "HEAD", base, env=env)
    changed = await read_git(path, "diff", "--name-only", "-z", "--no-renames", start, env=env)
    untracked = await read_git(path, "ls-files", "--others", "--exclude-standard", "-z", env=env)
    names = sorted({name for name in f"{changed}\0{untracked}".split("\0") if name})
    files = {name: await asyncio.to_thread(_read_changed, path, name) for name in names}
    return CopyChanges(start, files)


def _find_worktree_admin(common: Path, tree: Path) -> Path:
    """The directory in the repository's shared git directory ``common`` that git keeps the
    linked worktree at ``tree`` in, sharing ``common`` itself.

    Raises ``TreeFailed`` when the repository records no such worktree.
    """
    own = Path(os.path.realpath(tree)) / ".git"
    try:
        admins = sorted((common / "worktrees").iterdir())
    except OSError as error:
        raise TreeFailed(f"{tree} isn't one of the repository's worktrees: {error}") from error
    found = [admin for admin in admins if _is_admin_of(admin, own, common)]
    if not found:
        raise TreeFailed(f"{tree} isn't one of the repository's worktrees.")
    return found[0]


def _is_admin_of(admin: Path, own: Path, common: Path) -> bool:
    """Whether ``admin`` keeps the worktree whose ``.git`` is at ``own``, sharing the git
    directory ``common``."""
    try:
        gitdir = Path((admin / "gitdir").read_text().strip())
        shared = (admin / (admin / "commondir").read_text().strip()).resolve()
    except OSError, UnicodeDecodeError:
        return False
    return gitdir == own and shared == common.resolve()


def _read_changed(tree: Path, name: str) -> str | None:
    """The text of the file ``name`` in the tree at ``tree``, none if it's gone.

    Raises ``TreeFailed`` when it isn't a regular file of the tree's own, or can't be read as
    UTF-8 text.
    """
    try:
        return read_confined(tree, Path(name))
    except NotOwnFile as error:
        raise TreeFailed(f"{name} in {tree} isn't a regular file of the tree's own.") from error
    except (OSError, UnicodeDecodeError) as error:
        raise TreeFailed(f"Couldn't read {name} in {tree}: {error}") from error


async def rebase_onto(
    path: Path, base: str, base_name: str, env: Mapping[str, str] | None = None
) -> Merge:
    """Replay the work of the tree at ``path`` onto ``base``, the tip of the branch
    ``base_name``; a conflict leaves it as it was.

    Raises ``TreeFailed`` with git's own message when the rebase fails without one.
    """
    try:
        rebase = await try_git(path, ("rebase", "-q", base), env)
        if rebase.ok:
            return Merge("rebased")
        conflicts = await read_git(path, "diff", "--name-only", "--diff-filter=U", env=env)
    finally:  # Cancelled or failed too: never leave the tree mid-rebase.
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
    off too if they don't replay cleanly.

    Raises ``TreeFailed`` with git's message when git fails.
    """
    tip = await read_git(path, "rev-parse", "HEAD", env=env)
    ref = f"{SET_ASIDE_REFS}/{tip}"
    await read_git(path, "update-ref", ref, tip, env=env)
    return SetAside(ref, await _replay_onto(path, start, end, env))


async def _replay_onto(path: Path, start: str, end: str, env: Mapping[str, str] | None) -> Replay:
    """Replay the commits of the tree at ``path`` after ``end`` onto ``start``; if they don't
    replay cleanly, leave the tree at ``start``.

    Raises ``TreeFailed`` with git's message when git fails.
    """
    try:
        rebase = await try_git(path, ("rebase", "-q", "--onto", start, end), env)
    finally:  # Cancelled or failed too: never leave the tree mid-rebase.
        await _abort_rebase_shielded(path, env)
    if rebase.ok:
        return "replayed"
    await read_git(path, "reset", "-q", "--hard", start, env=env)
    return "dropped"


async def replay_commits(
    path: Path, start: str, end: str, env: Mapping[str, str] | None = None
) -> Replay:
    """Replay the commits after ``start`` up to ``end`` onto the tree at ``path``'s ``HEAD``,
    a commit each, kept even if it comes out empty; if they don't replay cleanly, leave the
    tree as it was and say they were dropped."""
    try:
        pick = await try_git(
            path, ("cherry-pick", "--keep-redundant-commits", f"{start}..{end}"), env
        )
    finally:  # Cancelled or failed too: never leave the tree mid-pick.
        await shielded(asyncio.ensure_future(_try_abort_pick(path, env)))
    return "replayed" if pick.ok else "dropped"


async def restore_commits(
    path: Path, start: str, end: str, env: Mapping[str, str] | None = None
) -> Restore:
    """Bring the commits after ``start`` up to ``end`` back onto the tree at ``path``'s
    ``HEAD``: replayed as :func:`replay_commits` does, if they replay cleanly; or else their
    changes applied by a three-way merge, not committed, any conflicts marked in the files and
    left for whoever works there; or, if git can't apply them either, the tree left as it was.

    Raises ``TreeFailed`` with git's message when git can't tell their changes.
    """
    if await replay_commits(path, start, end, env) == "replayed":
        return "replayed"
    # A patch with git's own prefixes and no tool of the user's between, as git apply reads it.
    shown = ("diff", "--binary", "--full-index", "--no-color", "--no-ext-diff", "--no-textconv")
    prefixes = ("--src-prefix=a/", "--dst-prefix=b/", start, end)
    patch = _check_git(await try_git(path, (*shown, *prefixes), env), shown).output
    apply = await try_git(path, ("apply", "--3way", "--allow-empty"), env, patch)
    if apply.ok:
        return "applied"
    conflicts = await read_git(path, "diff", "--name-only", "--diff-filter=U", env=env)
    return "applied" if conflicts else "refused"


async def _try_abort_pick(path: Path, env: Mapping[str, str] | None) -> None:
    """Abort the cherry-pick in progress in ``path``, if there is one; git refuses, harmlessly,
    when there's none."""
    await try_git(path, ("cherry-pick", "--abort"), env)


async def _abort_rebase_shielded(path: Path, env: Mapping[str, str] | None) -> None:
    """Abort the rebase in progress in ``path``, if there is one, finishing even when
    cancelled, and ignoring failures so the error that stopped it is the one raised."""
    await shielded(asyncio.ensure_future(_try_abort_rebase(path, env)))


async def _try_abort_rebase(path: Path, env: Mapping[str, str] | None) -> None:
    """Abort the rebase in progress in ``path``, if there is one, ignoring failures."""
    with contextlib.suppress(TreeFailed):
        await abort_rebase(path, env)


async def abort_rebase(path: Path, env: Mapping[str, str] | None = None) -> None:
    """Abort the rebase in progress in ``path``, if there is one."""
    states = await read_git(
        path, "rev-parse", "--git-path", "rebase-merge", "--git-path", "rebase-apply", env=env
    )
    for state in states.splitlines():
        if await asyncio.to_thread((path / state).exists):
            await read_git(path, "rebase", "--abort", env=env)
            return


class GitCoderTree:
    """The coder's worktree of the repository at ``root``.

    ``setup`` runs in the tree once, then whenever a file it watches changes; ``None`` skips it.
    """

    def __init__(self, root: str, setup: Setup | None = None) -> None:
        self._root = Path(root)
        self.setup = setup
        self.branch = BRANCH
        self._started = False
        self._base: str | None = None
        self._snapshots: set[Path] = set()
        self._copies: set[Path] = set()
        self._common: Path | None = None

    @property
    def root(self) -> Path:
        """The repository the tree is a worktree of."""
        return self._root

    async def prepare(self, keep: bool) -> str:
        await self.fix_base()
        path = await self._ensure()
        if not keep:
            await put_aside(path)
        await catch_up(path, await self._clean_base(path), str(self._base))
        stamp = await self._stamp()
        await set_up_tree(
            self.setup, path, partial(_read_stamp, stamp), partial(_write_stamp, stamp)
        )
        return str(path)

    async def fix_base(self) -> str | None:
        """The base branch: the one the main checkout is on the first time this is asked, kept
        from then on; ``None`` on a detached HEAD.

        Raises ``TreeFailed`` with git's message when git can't tell.
        """
        if not self._started:
            self._base = await find_checked_out(self._root)
            self._started = True
        return self._base

    async def commit(self, message: str) -> bool:
        return await commit_all(await self._coder(), message)

    async def integrate(self) -> Merge:
        base = coder = ""
        coder_in_base = base_in_coder = False
        if self._base is not None:
            base, coder = await read_tip(self._root, self._base), await self._tip(BRANCH)
            coder_in_base, base_in_coder = await read_ancestry(self._root, coder, base)
        step = merge_plan(self._base is not None, coder_in_base, base_in_coder)
        return await self._merge(step, base, coder)

    async def land(self, path: str, commit: str) -> Merge:
        raise TreeFailed(NO_CHECKOUT_LANDINGS)

    async def has_changes(self) -> bool:
        return await is_dirty(await self._coder())

    async def head(self) -> str:
        return await read_git(await self._coder(), "rev-parse", "HEAD")

    async def base_commit(self) -> str:
        return await read_git(self._root, "rev-parse", await self._base_ref())

    async def show(self, commits: Sequence[str]) -> str:
        return await read_git(self._root, "show", "--stat", "--patch", "--format=medium", *commits)

    async def messages(self, commits: Sequence[str]) -> list[str]:
        if not commits:  # Shown no commit, git shows HEAD.
            return []
        listed = await read_git(self._root, "show", "--no-patch", "-z", "--format=%B", *commits)
        # Each message ends in a NUL, so the last part is empty.
        return [message.strip() for message in listed.split("\0")[:-1]]

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        end = until if until is not None else await self._base_ref()
        listed = await read_git(self._root, "log", "--format=%s", "--reverse", f"{commit}..{end}")
        return listed.splitlines()

    async def changed_files(self, start: str, end: str) -> list[str]:
        # From where the two meet, as ``landed_since`` lists the commits after ``start``. The
        # options pin what the user's config could change: a move lists both its paths, rather
        # than only its new one, every path is from the repository's root, even from a
        # workspace in a subdirectory, and a submodule's change is listed even if set to be
        # ignored.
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

    async def set_aside(self, start: str, end: str) -> SetAside:
        return await set_commits_aside(await self._coder(), start, end)

    async def replay_aside(self, start: str, end: str) -> Replay:
        return await replay_commits(await self._coder(), start, end)

    async def restore_aside(self, start: str, end: str) -> Restore:
        return await restore_commits(await self._coder(), start, end)

    async def tracked_files(self, commit: str) -> list[str]:
        listed = await read_git(
            self._root, "ls-tree", "-r", "--full-tree", "--name-only", "-z", commit
        )
        return [path for path in listed.split("\0") if path]

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        # Only paths as git lists them can be tracked: one outside the repository, or not
        # normalized, would make git fail or name another. They're asked in batches, so no
        # command line grows past what the system takes.
        asked = sorted({path for path in paths if _is_git_path(path)})
        starts = range(0, len(asked), _PATHS_PER_LISTING)
        listed = [
            await self._list_entries(commit, asked[at : at + _PATHS_PER_LISTING]) for at in starts
        ]
        return frozenset(path for entries in listed for path in entries)

    async def _list_entries(self, commit: str, paths: Sequence[str]) -> list[str]:
        """The paths of the files, not directories, among ``paths`` that git tracks at
        ``commit``; each entry is "<mode> <type> <id>\\t<path>"."""
        listed = await read_git(
            self._root, "ls-tree", "--full-tree", "-z", commit, "--", *paths, env=_LITERAL_PATHS
        )
        entries = (entry.split("\t", 1) for entry in listed.split("\0") if entry)
        return [path for info, path in entries if info.split()[1] != "tree"]

    async def read_blob_ids(self, commit: str) -> dict[str, str]:
        # The whole tree, so callers pick paths from it and none is read as a pathspec's
        # pattern; each entry is "<mode> <type> <id>\t<path>".
        listed = await read_git(self._root, "ls-tree", "-r", "--full-tree", "-z", commit)
        entries = (entry.split("\t", 1) for entry in listed.split("\0") if entry)
        return {path: info.split()[2] for info, path in entries}

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        # One git for them all, each name on a line of its own, as git before 2.38 has no
        # ``cat-file -z``; the blobs as committed, before any filter or conversion the user's
        # config sets up.
        _refuse_line_breaks(paths)
        names = [f"{commit}:{path}" for path in paths]
        feed = "".join(f"{name}\n" for name in names).encode()
        args = ("cat-file", "--batch")
        result = _check_git(await try_git(self._root, args, None, feed), args)
        printed = io.BytesIO(result.output)
        return {path: _read_blob(printed, name) for path, name in zip(paths, names, strict=True)}

    async def snapshot(self, commit: str) -> str:
        sha = await self._sha(commit)
        path = await self._new_tree_dir(
            await self._snapshots_dir(), f"snapshot-{sha[:12]}-", "snapshot"
        )
        self._snapshots.add(path)
        try:
            await self._run_worktree("add", "-q", "--detach", str(path), sha)
        except BaseException:  # Cancellation too: the caller never gets the path to drop.
            await self._discard_snapshot(path)
            raise
        return str(path)

    async def copy(self, commit: str) -> str:
        sha = await self._sha(commit)
        path = await self._new_tree_dir(
            await self._copies_dir(), f"{COPY_PREFIX}{sha[:12]}-", "copy"
        )
        self._copies.add(path)
        try:
            await self._run_worktree("add", "-q", "--detach", str(path), sha)
            await self._set_up_copy(path)
        except BaseException:  # Cancellation too: the caller never gets the path to drop.
            await self._discard_snapshot(path)
            raise
        return str(path)

    async def drop_copy(self, path: str) -> None:
        await self.drop(path)
        self._copies.discard(Path(path))

    async def copies(self) -> list[str]:
        found = await asyncio.to_thread(
            _tree_dirs, await self._copies_dir(), (COPY_PREFIX,), "copies"
        )
        return sorted(str(path) for path in found - self._copies)

    async def read_changes(self, path: str, base: str) -> CopyChanges:
        # The copy's own .git is the agent's to change, so git reads the repository's record
        # of it instead, with whatever config could run a command pinned off.
        tree = Path(path)
        common = await self._common_dir()
        admin = await asyncio.to_thread(_find_worktree_admin, common, tree)
        located = {"GIT_DIR": str(admin), "GIT_WORK_TREE": str(tree)}
        drivers = await list_filter_drivers(tree, {**located, **write_pinned_env()})
        return await read_tree_changes(tree, base, {**located, **write_pinned_env(drivers)})

    async def _sha(self, commit: str) -> str:
        """The full id of ``commit``.

        Raises ``TreeFailed`` when it names no commit.
        """
        sha = await find_commit(self._root, commit)
        if sha is None:
            raise TreeFailed(f"{commit!r} names no commit")
        return sha

    async def _set_up_copy(self, path: Path) -> None:
        """Run the setup, if there is one, in the copy at ``path``."""
        if self.setup is None:
            return
        ok, output = await run_setup(self.setup.command, path)
        if not ok:
            raise TreeFailed(f"Setting up the copy at {path} failed: {output}")

    async def drop(self, path: str) -> None:
        # Twice forced: a snapshot may be locked, as a killed ``git worktree add`` leaves it.
        await self._run_worktree("remove", "--force", "--force", path)
        self._snapshots.discard(Path(path))

    async def _new_tree_dir(self, parent: Path, prefix: str, what: str) -> Path:
        """A new directory in ``parent`` for a ``what``, whose name starts with ``prefix``; when
        cancelled, the one the thread goes on to make is removed before the cancellation is
        raised."""
        making = asyncio.ensure_future(asyncio.to_thread(_make_tree_dir, parent, prefix, what))
        try:
            return await shielded(making)
        except asyncio.CancelledError:
            with contextlib.suppress(TreeFailed):  # It failed to make one: nothing to remove.
                await asyncio.to_thread(shutil.rmtree, making.result(), ignore_errors=True)
            raise

    async def _discard_snapshot(self, path: Path) -> None:
        """Remove the half-made snapshot or copy at ``path``, whether or not git registered it, even
        locked as a killed ``git worktree add`` leaves it, ignoring failures so the error that
        stopped it is the one raised."""
        try:
            with contextlib.suppress(TreeFailed):
                await self._try_worktree("remove", "--force", "--force", str(path))
            await asyncio.to_thread(shutil.rmtree, path, ignore_errors=True)
        finally:
            self._snapshots.discard(path)
            self._copies.discard(path)

    async def untracked(self) -> frozenset[str]:
        return await list_untracked(await self._coder())

    async def ignore(self, paths: Collection[str]) -> None:
        await asyncio.to_thread(add_ignores, await self._exclude(), paths)

    def use_setup(self, setup: Setup | None) -> None:
        self.setup = setup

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
        """The note on the snapshots in the repository this tree didn't make; none for none."""
        snapshots = await asyncio.to_thread(
            _tree_dirs, await self._snapshots_dir(), SNAPSHOT_PREFIXES, "snapshots"
        )
        return stale_snapshots_note(len(snapshots - self._snapshots))

    # Steps of prepare

    async def _ensure(self) -> Path:
        path = await self._coder()
        if await asyncio.to_thread((path / ".git").exists):
            await abort_rebase(path)  # One an interrupted run left, so its work survives.
            return path
        await self._run_worktree("prune")
        if await self._exists(BRANCH):
            await self._run_worktree("add", "-q", str(path), BRANCH)
        else:
            start = self._base or "HEAD"
            await self._run_worktree("add", "-q", "-b", BRANCH, str(path), start)
        return path

    async def _clean_base(self, path: Path) -> str:
        """The base branch's tip for the tree at ``path`` to catch up with; empty when there's
        no base branch or the tree has changes."""
        if self._base is None or await is_dirty(path):
            return ""
        return await read_tip(self._root, self._base)

    # Merging

    async def _merge(self, step: MergeStep, base: str, coder: str) -> Merge:
        """Carry out ``step`` to merge the coder's tip ``coder`` into the base branch's tip
        ``base``."""
        match step:
            case "detached" | "merged":
                return merge_without_moving(step)
            case "fast-forward":
                assert self._base is not None
                return await advance_branch(self._root, self._base, base, coder, BRANCH)
        return await rebase_onto(await self._coder(), base, str(self._base))

    # Paths

    async def _run_worktree(self, *args: str) -> str:
        """What ``git worktree args`` prints to stdout, run one at a time per repository.

        Raises ``TreeFailed`` with git's message when it fails.
        """
        return _check_git(await self._try_worktree(*args), ("worktree", *args)).text

    async def _try_worktree(self, *args: str) -> GitResult:
        """The result of ``git worktree args``, run one at a time per repository, as
        :func:`try_worktree` runs it."""
        return await try_worktree(self._root, await self._common_dir(), *args)

    async def _common_dir(self) -> Path:
        """The repository's shared git directory, found once."""
        if self._common is None:
            common = await find_git_common_dir(str(self._root))
            if common is None:
                raise TreeFailed(f"{self._root} isn't in a git repository, or git can't be run.")
            self._common = Path(common)
        return self._common

    async def _snapshots_dir(self) -> Path:
        """Orbit's directory in the repository, where the coder's tree and snapshots live."""
        return await self._common_dir() / ORBIT_DIR

    async def _copies_dir(self) -> Path:
        """The folder the copies are made in."""
        return await self._snapshots_dir() / COPIES_DIR

    async def _coder(self) -> Path:
        """The coder's tree."""
        return await self._snapshots_dir() / "coder"

    async def _stamp(self) -> Path:
        """The record of the setup last run in the coder's tree."""
        return await self._snapshots_dir() / "coder.synced"

    async def _exclude(self) -> Path:
        """The repository's git exclude file."""
        return await self._common_dir() / "info" / "exclude"

    # Refs

    async def find_base_branch(self) -> str | None:
        """The base branch: the one checked out when the tree started, or now, before it has."""
        return self._base if self._started else await find_checked_out(self._root)

    async def _base_ref(self) -> str:
        """The ref of the base: the base branch, or ``HEAD`` while there's none."""
        base = await self.find_base_branch()
        return f"refs/heads/{base}" if base else "HEAD"

    async def _tip(self, branch: str) -> str:
        return await read_tip(self._root, branch)

    async def _exists(self, branch: str) -> bool:
        return await ask_git(self._root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}")


def _listed_commit(line: str) -> Commit:
    """The commit a line of ``git log --format='%H %s'`` lists."""
    commit_id, _, subject = line.partition(" ")
    return Commit(commit_id, subject)


_LITERAL_PATHS = {"GIT_LITERAL_PATHSPECS": "1"}
"""The environment git reads every path in as itself, never as a pattern."""

_PATHS_PER_LISTING = 500
"""The most paths one ``git ls-tree`` is asked of, keeping its command line short."""


def _is_git_path(path: str) -> bool:
    """Whether ``path`` is one git could list from the repository's root: relative,
    normalized, inside it, and free of NULs."""
    return (
        "\0" not in path
        and posixpath.normpath(path) == path
        and path.split("/")[0] not in {"", ".", ".."}
    )


def _refuse_line_breaks(paths: Sequence[str]) -> None:
    """Refuse ``paths`` if one holds a newline or carriage return, which ``git cat-file
    --batch``, reading a name a line, would take as two names, or as one not there.

    Raises ``TreeFailed`` naming the first that does.
    """
    broken = next((path for path in paths if "\n" in path or "\r" in path), None)
    if broken is not None:
        raise TreeFailed(f"git cat-file can't read {broken!r}: its name holds a line break")


def _read_blob(printed: BinaryIO, name: str) -> str:
    """The text of the blob ``name``, its ends stripped, read from where ``printed``, what
    ``git cat-file --batch`` printed, has got to: a line ``<sha> blob <size>``, that many bytes
    and a newline.

    Raises ``TreeFailed`` when git printed anything else for it, such as that it's missing or
    a tree.
    """
    header = printed.readline().rstrip(b"\n").decode(errors="replace")
    match header.split(" "):
        case [_, "blob", size] if size.isdigit():
            content = printed.read(int(size))
            printed.read(1)  # The newline after it.
            return content.decode(errors="replace").strip()
    raise TreeFailed(f"git cat-file failed to read {name}: {header or 'nothing printed'}")
