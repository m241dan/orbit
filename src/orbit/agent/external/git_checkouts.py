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
from orbit.wording import word_error, word_os_error

CHECKOUTS_DIR = "checkouts"
CHECKOUT_REFS = "refs/orbit/checkouts/"
RUN_REFS = "refs/orbit/runs/"
ALTERNATES = Path(".git") / "objects" / "info" / "alternates"

_MAKE_LOCK_BY_CHECKOUT_PATH: weakref.WeakValueDictionary[Path, asyncio.Lock] = (
    weakref.WeakValueDictionary()
)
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


def check_alternates(path: Path) -> None:
    """Check that the object directories the checkout at ``path`` borrows from are there. Raises
    ``TreeFailed`` naming the first that's missing, or when it borrows from none or its
    alternates file can't be read."""
    missing = [borrowed for borrowed in _read_alternates(path) if not borrowed.is_dir()]
    if missing:
        raise TreeFailed(f"The checkout {path} borrows objects from {missing[0]}, which is gone.")


def _read_alternates(path: Path) -> list[Path]:
    listed = path / ALTERNATES
    with confine_checkout_errors(
        path,
        ALTERNATES,
        lambda reason: f"Couldn't read {listed}, so {path} isn't a shared checkout: {reason}",
    ):
        text = read_confined(path, ALTERNATES)
    if text is None:
        raise TreeFailed(f"There's no {listed}, so {path} isn't a shared checkout.")
    return [listed.parent.parent / line.strip() for line in text.splitlines() if line.strip()]


@contextlib.contextmanager
def confine_checkout_errors(
    tree: Path, relative: Path, failure: Callable[[str], str]
) -> Iterator[None]:
    """Run the block, which reads or writes the file ``relative`` in the checkout at ``tree``
    through ``confined_files``. Raises ``TreeFailed`` with the refusal of the file when it isn't
    its own, and with the message ``failure`` makes of the reason when the file can't be read,
    written or decoded (``OSError``, ``UnicodeDecodeError``); any other error passes through."""
    try:
        yield
    except NotOwnFile as error:
        raise TreeFailed(word_not_own_file(str(tree), str(relative))) from error
    except (OSError, UnicodeDecodeError) as error:
        raise TreeFailed(failure(word_error(error))) from error


def find_checkouts_dir(state_dir: Path | str, workspace_id: str) -> Path | None:
    return Path(state_dir) / CHECKOUTS_DIR / workspace_id if is_path_segment(workspace_id) else None


def find_checkout_path(state_dir: Path | str, workspace_id: str, name: str) -> Path | None:
    directory = find_checkouts_dir(state_dir, workspace_id)
    if directory is None or not is_path_segment(name) or name.startswith("."):
        return None
    return directory / name


class GitCheckouts:
    def __init__(self, state_dir: Path | str, mirrors: Callable[[str], GitMirror]) -> None:
        self._state_dir = Path(state_dir)
        self._root = self._state_dir / CHECKOUTS_DIR
        self._mirrors = mirrors

    async def make(
        self, workspace_id: str, commit: str, name: str, *, branch: str | None = None
    ) -> str:
        """Make the checkout ``name`` at ``commit``, detached or on a new ``branch``, and return
        its path; one that fails or is cancelled partway leaves nothing at its path and its ref
        as it was. Makes of one name take turns."""
        target = self._build_path(workspace_id, name)
        async with _MAKE_LOCK_BY_CHECKOUT_PATH.setdefault(target, asyncio.Lock()):
            if target.exists():
                raise TreeFailed(f"A checkout named {name} is already at {target}.")
            mirror = Path(await self._mirrors(workspace_id).sync())
            resolved = await _resolve(mirror, commit)
            await _claim_and_build(mirror, target, f"{CHECKOUT_REFS}{name}", resolved, branch)
        return str(target)

    async def make_workroom(self, workspace_id: str, name: str) -> str:
        """Make the empty directory ``name`` among the checkouts, deleting what an earlier orbit
        left under it first, and return its path. Makes of one name take turns."""
        target = self._build_path(workspace_id, name)
        async with _MAKE_LOCK_BY_CHECKOUT_PATH.setdefault(target, asyncio.Lock()):
            await _remove_directory(target)
            await _build_empty(target)
        return str(target)

    async def keep_directory(self, workspace_id: str, name: str) -> str:
        target = self._build_path(workspace_id, name)
        try:
            await asyncio.to_thread(target.mkdir, parents=True, exist_ok=True)
        except OSError as error:
            raise TreeFailed(f"Couldn't make {target}: {word_os_error(error)}") from error
        return str(target)

    async def collect(self, path: str, message: str) -> str | None:
        """Commit everything in the checkout at ``path`` and fetch the commit into the mirror;
        returns it, or ``None`` when there was nothing to commit. Run it only once nothing else
        can write to the checkout, as its ``.git`` is checked only as each git command starts."""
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
        ``base``, and that commit. They're compared through the mirror, so nothing the checkout's
        ``.git`` sets runs, even while the agent is still working."""
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        head = await read_git(tree, "rev-parse", "--verify", "HEAD", env=await pin_config(tree))
        mirror = Path(await self._mirrors(workspace_id).sync())
        with _make_index(tree) as index:
            return await _read_changes(tree, head, base, _build_read_env(mirror, tree, index))

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        for relative, text in files.items():
            await asyncio.to_thread(_write_checkout_file, tree, Path(relative), text)

    async def drop(self, path: str) -> None:
        workspace_id, name = self._split_path(path)
        await _remove_directory(self._build_path(workspace_id, name))
        mirror = self._mirrors(workspace_id).path
        if not mirror.is_dir():
            return
        for ref in (f"{CHECKOUT_REFS}{name}", f"{RUN_REFS}{name}"):
            await read_git(mirror, "update-ref", "-d", ref)

    async def find(self, workspace_id: str, name: str) -> str | None:
        """The path of the checkout ``name``, or ``None`` when there isn't one. Raises
        ``TreeFailed`` when the objects it borrows are gone."""
        target = self._build_path(workspace_id, name)
        if not target.is_dir():
            return None
        check_alternates(target)
        return str(target)

    def _build_path(self, workspace_id: str, name: str) -> Path:
        path = find_checkout_path(self._state_dir, workspace_id, name)
        if path is None:
            refused = workspace_id if not is_path_segment(workspace_id) else name
            raise TreeFailed(f"{refused!r} can't name a checkout.")
        return path

    def _split_path(self, path: str) -> tuple[str, str]:
        tree = Path(path).resolve()
        if tree.parent.parent != self._root.resolve():
            raise TreeFailed(f"{path} isn't a checkout in {self._root}.")
        return tree.parent.name, tree.name


@contextlib.contextmanager
def _make_index(tree: Path) -> Iterator[Path]:
    try:
        with tempfile.TemporaryDirectory(prefix="orbit-index-") as directory:
            yield Path(directory) / "index"
    except OSError as error:
        raise TreeFailed(
            f"Couldn't make an index to read {tree} with: {word_os_error(error)}"
        ) from error


def _build_read_env(mirror: Path, tree: Path, index: Path) -> dict[str, str]:
    return {
        "GIT_DIR": str(mirror),
        "GIT_WORK_TREE": str(tree),
        "GIT_INDEX_FILE": str(index),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(tree / ".git" / "objects"),
    }


async def _read_changes(
    tree: Path, head: str, base: str, located: Mapping[str, str]
) -> CopyChanges:
    drivers = await list_filter_drivers(tree, {**located, **write_pinned_env()})
    env = {**located, **write_pinned_env(drivers)}
    start = await read_git(tree, "merge-base", head, base, env=env)
    await read_git(tree, "read-tree", start, env=env)
    diff = ("diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=dirty", start)
    changed = await read_git(tree, *diff, env=env)
    untracked = await read_git(tree, "ls-files", "--others", "--exclude-standard", "-z", env=env)
    names = sorted({name for name in f"{changed}\0{untracked}".split("\0") if name})
    files = {name: await asyncio.to_thread(_read_changed, tree, name) for name in names}
    return CopyChanges(start, files)


def _read_changed(tree: Path, name: str) -> str | None:
    try:
        return read_confined(tree, Path(name))
    except NotOwnFile as error:
        raise TreeFailed(f"{name} in {tree} isn't a regular file of the tree's own.") from error
    except (OSError, UnicodeDecodeError) as error:
        raise TreeFailed(f"Couldn't read {name} in {tree}: {word_error(error)}") from error


def _write_checkout_file(tree: Path, relative: Path, text: str | None) -> None:
    with confine_checkout_errors(
        tree, relative, lambda reason: f"Couldn't write {relative} in {tree}: {reason}"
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
    try:
        await build_in_place(target, lambda building: _clone(mirror, building, commit, branch))
    except BuildingDirFailed as error:
        raise TreeFailed(f"Couldn't make {target.parent}: {word_os_error(error.error)}") from error
    except OSError as error:
        raise TreeFailed(f"Couldn't make the checkout {target}: {word_os_error(error)}") from error


async def _build_empty(target: Path) -> None:
    try:
        await build_in_place(target, _leave_empty)
    except BuildingDirFailed as error:
        raise TreeFailed(f"Couldn't make {target.parent}: {word_os_error(error.error)}") from error
    except OSError as error:
        raise TreeFailed(f"Couldn't make the workroom {target}: {word_os_error(error)}") from error


async def _leave_empty(building: Path) -> None: ...


async def _clone(mirror: Path, target: Path, commit: str, branch: str | None) -> None:
    await read_git(
        target.parent, "clone", "--quiet", "--shared", "--no-checkout", str(mirror), str(target)
    )
    checking_out = ("--detach", commit) if branch is None else ("-b", branch, commit)
    await read_git(target, "checkout", "--quiet", *checking_out, env=await pin_config(target))
    check_alternates(target)


async def _claim_and_build(
    mirror: Path, target: Path, ref: str, commit: str, branch: str | None
) -> None:
    previous = await find_commit(mirror, ref)
    await _write_ref(mirror, ref, commit, previous)
    try:
        await _build(mirror, target, commit, branch)
    except BaseException:
        await waited_out(_restore_ref(mirror, ref, commit, previous))
        raise


async def _write_ref(mirror: Path, ref: str, commit: str, previous: str | None) -> None:
    try:
        await read_git(mirror, "update-ref", ref, commit, previous or "")
    except asyncio.CancelledError:
        await waited_out(_restore_ref(mirror, ref, commit, previous))
        raise


async def _restore_ref(mirror: Path, ref: str, commit: str, previous: str | None) -> None:
    restoring = ("-d", ref, commit) if previous is None else (ref, previous, commit)
    with contextlib.suppress(TreeFailed):
        await read_git(mirror, "update-ref", *restoring)


async def _resolve(mirror: Path, commit: str) -> str:
    resolved = await find_commit(mirror, commit)
    if resolved is None:
        raise TreeFailed(f"The mirror {mirror} has no commit {commit}.")
    return resolved


async def pin_config(tree: Path) -> dict[str, str]:
    """The environment that pins off, for git in the checkout at ``tree``, whatever its config
    could run, once its own config is checked. Raises ``TreeFailed`` when its ``.git`` isn't a
    directory of its own, or its config holds anything ``git clone`` doesn't write."""
    await _check_config(tree)
    return write_pinned_env(await list_filter_drivers(tree, write_pinned_env()))


async def _check_config(tree: Path) -> None:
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
    return [
        name
        for name in names
        if name
        and name not in TRUSTED_CONFIG
        and not (name.startswith("branch.") and name.endswith((".remote", ".merge")))
    ]


async def _remove_directory(directory: Path) -> None:
    try:
        await asyncio.to_thread(remove_moved_aside, directory)
    except OSError as error:
        raise TreeFailed(f"Couldn't delete {directory}: {word_os_error(error)}") from error
