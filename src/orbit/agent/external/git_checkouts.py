"""Shared checkouts from a workspace's mirror: trees in orbit's state directory, at
``checkouts/<workspace-id>/<name>``, that borrow the mirror's objects and name nothing of the
main repository.

Each checkout's commit is kept in the mirror under ``refs/orbit/checkouts/<name>``, and the
commit it collects under ``refs/orbit/runs/<name>``, so pruning the mirror never deletes an
object a checkout borrows.

A checkout's ``.git`` is untrusted: whatever works in the tree can change it. So every git
command orbit runs in a checkout first checks its config holds only what ``git clone`` writes,
and runs with hooks, fsmonitor, the ssh command, signing, submodule recursion and every filter
driver pinned off. Those checks are made once, as a command starts: a filter driver defined
later, or a ``.git`` swapped for a symlink or a ``gitdir:`` file after them, goes unseen. So
``collect`` must run only once nothing else can write to the checkout, such as with its
container stopped. ``read_changes``, which runs while the agent may still be working, asks the
checkout's ``.git`` only for its ``HEAD``, and compares its files through the mirror's.
"""

import asyncio
import contextlib
import os
import tempfile
import weakref
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path

from orbit.agent.application.ports import CopyChanges, TreeFailed
from orbit.agent.domain.coder_tree import word_not_own_file
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.external.confined_files import (
    NotOwnFile,
    open_dir,
    read_confined,
    write_confined,
)
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import commit_all, find_commit, list_filter_drivers, read_git
from orbit.agent.external.moved_dirs import (
    BuildingDirFailed,
    build_in_place,
    remove_moved_aside,
)
from orbit.agent.external.pinned_config import write_pinned_env
from orbit.execution.cancelling import waited_out

CHECKOUTS_DIR = "checkouts"
"""The folder in the state directory the checkouts are made in."""
CHECKOUT_REFS = "refs/orbit/checkouts/"
"""Where the mirror keeps each checkout's commit, by its name."""
RUN_REFS = "refs/orbit/runs/"
"""Where the mirror keeps the commit each checkout collected, by its name."""
ALTERNATES = Path(".git") / "objects" / "info" / "alternates"
"""Where a checkout names the object directories it borrows from."""

# One per checkout's path, held by a make from checking the name is free until it's renamed
# into place, so two makes of one name can't both write its ref. Held weakly, so a lock goes
# once no make holds or waits on it: each run's checkout has a name of its own.
_LOCKS: weakref.WeakValueDictionary[Path, asyncio.Lock] = weakref.WeakValueDictionary()
TRUSTED_CONFIG = frozenset(
    {
        "core.repositoryformatversion",
        "core.filemode",
        "core.bare",
        "core.logallrefupdates",
        "core.symlinks",
        "core.ignorecase",
        "core.precomposeunicode",
        "extensions.objectformat",
        "extensions.refstorage",
        "remote.origin.url",
        "remote.origin.fetch",
    }
)
"""The keys a checkout's own config may set, besides its branches' upstreams: what
``git clone`` writes."""


def check_alternates(path: Path) -> None:
    """Check that the object directories the checkout at ``path`` borrows from are there.

    Raises ``TreeFailed`` naming the first that's missing, or when it borrows from none.
    """
    missing = [borrowed for borrowed in _read_alternates(path) if not borrowed.is_dir()]
    if missing:
        raise TreeFailed(f"The checkout {path} borrows objects from {missing[0]}, which is gone.")


def _read_alternates(path: Path) -> list[Path]:
    """The object directories the checkout at ``path`` borrows from, its alternates file read
    through descriptors that follow no symlink and wait on no FIFO.

    Raises ``TreeFailed`` when its alternates file, or a directory above it, isn't its own, or
    it's missing or can't be read.
    """
    listed = path / ALTERNATES
    with confine_checkout_errors(
        path,
        ALTERNATES,
        lambda error: f"Couldn't read {listed}, so {path} isn't a shared checkout: {error}",
    ):
        text = read_confined(path, ALTERNATES)
    if text is None:
        raise TreeFailed(f"There's no {listed}, so {path} isn't a shared checkout.")
    # A relative path is relative to the checkout's object directory.
    return [listed.parent.parent / line.strip() for line in text.splitlines() if line.strip()]


@contextlib.contextmanager
def confine_checkout_errors(
    tree: Path, relative: Path, failure: Callable[[Exception], str]
) -> Iterator[None]:
    """Run the block, which reads or writes the file ``relative`` in the checkout at ``tree``
    through ``confined_files``, turning its errors into ``TreeFailed``.

    Raises ``TreeFailed`` with the refusal of the file when it, or a directory above it, isn't
    its own, and with the message ``failure`` makes of the error when it can't be read, written
    or decoded.
    """
    try:
        yield
    except NotOwnFile as error:
        raise TreeFailed(word_not_own_file(str(tree), str(relative))) from error
    except (OSError, UnicodeDecodeError) as error:
        raise TreeFailed(failure(error)) from error


def find_checkouts_dir(state_dir: Path | str, workspace_id: str) -> Path | None:
    """The folder the workspace ``workspace_id``'s checkouts are made in, in ``state_dir``;
    none when its id isn't one path segment, so it can't name one."""
    return Path(state_dir) / CHECKOUTS_DIR / workspace_id if is_path_segment(workspace_id) else None


def find_checkout_path(state_dir: Path | str, workspace_id: str, name: str) -> Path | None:
    """Where the workspace ``workspace_id``'s checkout ``name`` lives in ``state_dir``; none
    when either isn't one path segment, or ``name`` starts with a dot."""
    directory = find_checkouts_dir(state_dir, workspace_id)
    # Hidden names are those of checkouts being built or deleted.
    if directory is None or not is_path_segment(name) or name.startswith("."):
        return None
    return directory / name


class GitCheckouts:
    """The shared checkouts kept in ``state_dir``, each made from the mirror ``mirrors`` gives
    for its workspace id."""

    def __init__(self, state_dir: Path | str, mirrors: Callable[[str], GitMirror]) -> None:
        self._state_dir = Path(state_dir)
        self._root = self._state_dir / CHECKOUTS_DIR
        self._mirrors = mirrors

    async def make(
        self, workspace_id: str, commit: str, name: str, *, branch: str | None = None
    ) -> str:
        """Make the checkout ``name`` of the workspace ``workspace_id`` at ``commit``, from its
        mirror caught up with the main checkout, detached, or on a new ``branch`` there if
        given; returns its path. It's built under a hidden name of its own beside that path and
        renamed into place last, so a checkout that fails or is cancelled partway leaves
        nothing at its path, and its ref as it was before. Makes of one name take turns, from
        checking the name is free to the rename.

        Raises ``TreeFailed`` when a name isn't one path segment, starts with a dot or is
        already in use, or git fails.
        """
        target = self._build_path(workspace_id, name)
        async with _LOCKS.setdefault(target, asyncio.Lock()):
            if target.exists():
                raise TreeFailed(f"A checkout named {name} is already at {target}.")
            mirror = Path(await self._mirrors(workspace_id).sync())
            resolved = await _resolve(mirror, commit)
            await _claim_and_build(mirror, target, f"{CHECKOUT_REFS}{name}", resolved, branch)
        return str(target)

    async def make_workroom(self, workspace_id: str, name: str) -> str:
        """Make the empty directory ``name`` among the workspace ``workspace_id``'s checkouts,
        whatever an earlier orbit left under its name deleted first, and built in place as
        ``make`` builds a checkout; returns its path. Makes of one name take turns.

        Raises ``TreeFailed`` when a name isn't one path segment or starts with a dot, or the
        directory can't be deleted, made or renamed.
        """
        target = self._build_path(workspace_id, name)
        async with _LOCKS.setdefault(target, asyncio.Lock()):
            await _remove_directory(target)
            await _build_empty(target)
        return str(target)

    async def collect(self, path: str, message: str) -> str | None:
        """Commit everything in the checkout at ``path`` with ``message``, as ``GitCoderTree``
        commits, and fetch the commit into the mirror under ``refs/orbit/runs/<name>``;
        returns it, or ``None`` when there was nothing to commit.

        Raises ``TreeFailed`` when ``path`` isn't one of these checkouts, its config holds
        anything ``git clone`` doesn't write, or git fails.
        """
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        pinned = await pin_config(tree)
        if not await commit_all(tree, message, pinned):
            return None
        commit = await read_git(tree, "rev-parse", "HEAD", env=pinned)
        mirror = self._mirrors(workspace_id)
        async with mirror.lock:
            await read_git(mirror.path, "fetch", "--quiet", str(tree), f"+HEAD:{RUN_REFS}{name}")
        return commit

    async def read_changes(self, path: str, base: str) -> CopyChanges:
        """The files the checkout at ``path`` changed since the commit its ``HEAD`` shares with
        ``base``, committed or not, untracked ones included, by path, each one's text, or
        ``None`` for one deleted; and that commit. They're compared through the mirror, caught
        up with the main checkout, so nothing the checkout's ``.git`` sets runs.

        Raises ``TreeFailed`` when ``path`` isn't one of these checkouts, its config holds
        anything ``git clone`` doesn't write, a changed file isn't a regular file of its own or
        isn't UTF-8 text, or git fails.
        """
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        head = await read_git(tree, "rev-parse", "--verify", "HEAD", env=await pin_config(tree))
        mirror = Path(await self._mirrors(workspace_id).sync())
        with _make_index(tree) as index:
            return await _read_changes(tree, head, base, _build_read_env(mirror, tree, index))

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        """Write ``files`` into the checkout at ``path``, by path from its root, each one's
        text, or ``None`` to delete it, through directories opened without following a
        symlink.

        Raises ``TreeFailed`` when ``path`` isn't one of these checkouts, or a file, or a
        directory on its way, isn't its own or can't be written or deleted.
        """
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        for relative, text in files.items():
            await asyncio.to_thread(_write_checkout_file, tree, Path(relative), text)

    async def drop(self, path: str) -> None:
        """Delete the checkout at ``path``, if it's there, then the refs its mirror kept for
        it, if the mirror's there.

        Raises ``TreeFailed`` when ``path`` isn't one of these checkouts, it can't be deleted,
        or git fails.
        """
        workspace_id, name = self._split_path(path)
        await _remove_directory(self._build_path(workspace_id, name))
        mirror = self._mirrors(workspace_id).path
        if not mirror.is_dir():
            return
        for ref in (f"{CHECKOUT_REFS}{name}", f"{RUN_REFS}{name}"):
            await read_git(mirror, "update-ref", "-d", ref)

    async def find(self, workspace_id: str, name: str) -> str | None:
        """The path of the workspace ``workspace_id``'s checkout ``name``, its borrowed objects
        checked; ``None`` when there isn't one.

        Raises ``TreeFailed`` when a name isn't one path segment, or the objects it borrows
        are gone.
        """
        target = self._build_path(workspace_id, name)
        if not target.is_dir():
            return None
        check_alternates(target)
        return str(target)

    def _build_path(self, workspace_id: str, name: str) -> Path:
        """Where the workspace ``workspace_id``'s checkout ``name`` lives.

        Raises ``TreeFailed`` when either isn't one path segment.
        """
        path = find_checkout_path(self._state_dir, workspace_id, name)
        if path is None:
            refused = workspace_id if not is_path_segment(workspace_id) else name
            raise TreeFailed(f"{refused!r} can't name a checkout.")
        return path

    def _split_path(self, path: str) -> tuple[str, str]:
        """The workspace id and name of the checkout at ``path``.

        Raises ``TreeFailed`` when ``path`` isn't where one of these checkouts lives.
        """
        tree = Path(path).resolve()
        if tree.parent.parent != self._root.resolve():
            raise TreeFailed(f"{path} isn't a checkout in {self._root}.")
        return tree.parent.name, tree.name


@contextlib.contextmanager
def _make_index(tree: Path) -> Iterator[Path]:
    """Where git may keep an index of its own while it reads the checkout at ``tree``, deleted
    on the way out.

    Raises ``TreeFailed`` when its directory can't be made or deleted.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="orbit-index-") as directory:
            yield Path(directory) / "index"
    except OSError as error:
        raise TreeFailed(f"Couldn't make an index to read {tree} with: {error}") from error


def _build_read_env(mirror: Path, tree: Path, index: Path) -> dict[str, str]:
    """The environment that has git read the files of the checkout at ``tree`` against the
    commits of ``mirror`` and the checkout's own, with the config of ``mirror`` and the index
    ``index``."""
    return {
        "GIT_DIR": str(mirror),
        "GIT_WORK_TREE": str(tree),
        "GIT_INDEX_FILE": str(index),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(tree / ".git" / "objects"),
    }


async def _read_changes(
    tree: Path, head: str, base: str, located: Mapping[str, str]
) -> CopyChanges:
    """What the files of the checkout at ``tree`` changed since the commit ``head`` shares with
    ``base``, and that commit, git reading them as the environment ``located`` has it, with
    whatever config could run a command pinned off.

    Raises ``TreeFailed`` when git fails or a changed file can't be read.
    """
    drivers = await list_filter_drivers(tree, {**located, **write_pinned_env()})
    env = {**located, **write_pinned_env(drivers)}
    start = await read_git(tree, "merge-base", head, base, env=env)
    await read_git(tree, "read-tree", start, env=env)
    # A submodule's own .git is the agent's too: git only compares its commit, running nothing.
    diff = ("diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=dirty", start)
    changed = await read_git(tree, *diff, env=env)
    untracked = await read_git(tree, "ls-files", "--others", "--exclude-standard", "-z", env=env)
    names = sorted({name for name in f"{changed}\0{untracked}".split("\0") if name})
    files = {name: await asyncio.to_thread(_read_changed, tree, name) for name in names}
    return CopyChanges(start, files)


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


def _write_checkout_file(tree: Path, relative: Path, text: str | None) -> None:
    """Write ``text`` to the file ``relative`` in the checkout at ``tree``, or delete it, if
    it's there, when that's ``None``.

    Raises ``TreeFailed`` when it, or a directory above it, isn't its own, or it can't be
    written or deleted.
    """
    with confine_checkout_errors(
        tree, relative, lambda error: f"Couldn't write {relative} in {tree}: {error}"
    ):
        if text is not None:
            write_confined(tree, relative, text)
            return
        with (
            open_dir(tree, relative.parent.parts) as directory,
            contextlib.suppress(FileNotFoundError),
        ):
            os.unlink(relative.name, dir_fd=directory)


async def _build(mirror: Path, target: Path, commit: str, branch: str | None) -> None:
    """Make the checkout at ``target`` as ``_clone`` does, in place as ``build_in_place``
    makes a directory.

    Raises ``TreeFailed`` when git fails or a directory can't be made or renamed.
    """
    try:
        await build_in_place(target, lambda building: _clone(mirror, building, commit, branch))
    except BuildingDirFailed as error:
        raise TreeFailed(f"Couldn't make {target.parent}: {error}") from error
    except OSError as error:
        raise TreeFailed(f"Couldn't make the checkout {target}: {error}") from error


async def _build_empty(target: Path) -> None:
    """Make the empty directory ``target`` in place, as ``build_in_place`` makes a directory.

    Raises ``TreeFailed`` when a directory can't be made or renamed.
    """
    try:
        await build_in_place(target, _leave_empty)
    except BuildingDirFailed as error:
        raise TreeFailed(f"Couldn't make {target.parent}: {error}") from error
    except OSError as error:
        raise TreeFailed(f"Couldn't make the workroom {target}: {error}") from error


async def _leave_empty(building: Path) -> None:
    """Build nothing in ``building``, so it stays empty."""


async def _clone(mirror: Path, target: Path, commit: str, branch: str | None) -> None:
    """Clone ``mirror`` into the empty directory ``target``, borrowing its objects, and check
    out ``commit``, detached, or on a new ``branch`` there if given; then check the borrowed
    objects.

    Raises ``TreeFailed`` when git fails.
    """
    await read_git(
        target.parent, "clone", "--quiet", "--shared", "--no-checkout", str(mirror), str(target)
    )
    checking_out = ("--detach", commit) if branch is None else ("-b", branch, commit)
    await read_git(target, "checkout", "--quiet", *checking_out, env=await pin_config(target))
    check_alternates(target)


async def _claim_and_build(
    mirror: Path, target: Path, ref: str, commit: str, branch: str | None
) -> None:
    """Point ``ref`` in ``mirror`` at ``commit`` and build the checkout at ``target`` as
    ``_build`` does; on every failure, cancellation included, put ``ref`` back as it was, if
    it's still this make's.

    Raises ``TreeFailed`` when something else moves ``ref`` meanwhile, git fails, or a
    directory can't be made or renamed.
    """
    previous = await find_commit(mirror, ref)
    await _write_ref(mirror, ref, commit, previous)
    try:
        await _build(mirror, target, commit, branch)
    except BaseException:
        await waited_out(_restore_ref(mirror, ref, commit, previous))
        raise


async def _write_ref(mirror: Path, ref: str, commit: str, previous: str | None) -> None:
    """Point ``ref`` in ``mirror`` at ``commit``, only if it still names ``previous``, or is
    still absent when that's ``None``; if cancelled, put it back as it was.

    Raises ``TreeFailed`` when git refuses, writing nothing.
    """
    try:
        await read_git(mirror, "update-ref", ref, commit, previous or "")
    except asyncio.CancelledError:
        await waited_out(_restore_ref(mirror, ref, commit, previous))
        raise


async def _restore_ref(mirror: Path, ref: str, commit: str, previous: str | None) -> None:
    """Put ``ref`` in ``mirror`` back at ``previous``, or delete it when that's ``None``, only
    if it still names ``commit``, ignoring a failure, so the error that stopped a make is the
    one raised."""
    restoring = ("-d", ref, commit) if previous is None else (ref, previous, commit)
    with contextlib.suppress(TreeFailed):
        await read_git(mirror, "update-ref", *restoring)


async def _resolve(mirror: Path, commit: str) -> str:
    """The full name of ``commit`` in ``mirror``.

    Raises ``TreeFailed`` when the mirror has no such commit.
    """
    resolved = await find_commit(mirror, commit)
    if resolved is None:
        raise TreeFailed(f"The mirror {mirror} has no commit {commit}.")
    return resolved


async def pin_config(tree: Path) -> dict[str, str]:
    """The environment that pins, for git in the checkout at ``tree``, its hooks, fsmonitor,
    ssh command, signing programs, submodule recursion and every filter driver git's config
    defines off, once its own config is checked.

    Raises ``TreeFailed`` when its ``.git`` isn't a directory of its own, or its config holds
    anything ``git clone`` doesn't write.
    """
    await _check_config(tree)
    return write_pinned_env(await list_filter_drivers(tree, write_pinned_env()))


async def _check_config(tree: Path) -> None:
    """Check that the checkout at ``tree`` keeps its own ``.git`` directory, whose config sets
    only what ``git clone`` writes.

    Raises ``TreeFailed`` naming what it found otherwise.
    """
    git_dir = tree / ".git"
    if git_dir.is_symlink() or not git_dir.is_dir() or (git_dir / "commondir").exists():
        raise TreeFailed(f"{tree} isn't a shared checkout: its .git isn't a directory of its own.")
    listed = await read_git(
        tree,
        "config",
        "--local",
        "--list",
        "--name-only",
        "-z",
        env=write_pinned_env(),
    )
    untrusted = find_untrusted_config(listed.split("\0"))
    if untrusted:
        raise TreeFailed(
            f"The checkout {tree} sets config orbit doesn't trust: {', '.join(untrusted)}."
        )


def find_untrusted_config(names: Iterable[str]) -> list[str]:
    """The config keys among ``names`` that a checkout's own config mustn't set: all but
    ``TRUSTED_CONFIG`` and its branches' upstreams."""
    return [
        name
        for name in names
        if name
        and name not in TRUSTED_CONFIG
        and not (name.startswith("branch.") and name.endswith((".remote", ".merge")))
    ]


async def _remove_directory(directory: Path) -> None:
    """Delete ``directory`` and all it holds, if it's there, and what an earlier attempt left
    of it. It's moved aside first, so a deletion that stops partway leaves nothing at its path.

    Raises ``TreeFailed`` when it can't.
    """
    try:
        await asyncio.to_thread(remove_moved_aside, directory)
    except OSError as error:
        raise TreeFailed(f"Couldn't delete {directory}: {error}") from error
