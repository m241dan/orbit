import asyncio
import contextlib
import os
import tempfile
import weakref
from collections.abc import Awaitable, Callable, Collection, Iterable, Iterator, Mapping, Sequence
from pathlib import Path

from orbit.agent.application.ports import (
    CheckoutFailed,
    CopyChanges,
    CopyFileReadFailed,
    FilesTooLarge,
    TreeFailed,
)
from orbit.agent.domain.coder_tree import word_not_own_file
from orbit.agent.domain.command_endings import FileEnds
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.domain.proving import is_repository_path
from orbit.agent.external.confined_files import (
    NotOwnFile,
    is_confined_dir,
    measure_confined,
    open_dir,
    read_confined,
    read_confined_ends,
    read_confined_head,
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
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import waited_out
from orbit.protocol.privacy import TMP_DIRECTORY
from orbit.wording import word_error, word_os_error

CHECKOUTS_DIR = "checkouts"
CHECKOUT_REFS = "refs/orbit/checkouts/"
RUN_REFS = "refs/orbit/runs/"
ALTERNATES = Path(".git") / "objects" / "info" / "alternates"
SYMLINK_MODE = "120000"
_LITERAL_PATHS = {"GIT_LITERAL_PATHSPECS": "1"}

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
        as it was. Makes of one name take turns. Raises :class:`CheckoutFailed` when it can't be
        made."""
        try:
            return await self._make(workspace_id, commit, name, branch)
        except TreeFailed as error:
            raise CheckoutFailed(str(error)) from error

    async def _make(self, workspace_id: str, commit: str, name: str, branch: str | None) -> str:
        target = self._build_path(workspace_id, name)
        async with _MAKE_LOCK_BY_CHECKOUT_PATH.setdefault(target, asyncio.Lock()):
            if target.exists():
                raise TreeFailed(f"A checkout named {name} is already at {target}.")
            mirror = Path(await self._mirrors(workspace_id).sync())
            resolved = await _resolve(mirror, commit)
            await _claim_and_build(mirror, target, f"{CHECKOUT_REFS}{name}", resolved, branch)
        return str(target)

    async def move(self, path: str, commit: str) -> None:
        """Check out ``commit`` detached in the checkout at ``path``, from the mirror caught up
        with the repository, fetching it first when the checkout can't see it, and point the
        checkout's ref at it; a failure or cancel leaves the ref naming ``commit`` when the
        checkout's HEAD ends there, else the commit the ref named before, even when HEAD is a
        commit only the checkout has, and git leaves the files as they were when it refuses.
        Cancelled, it waits for git to finish. Moves and makes of one checkout take turns."""
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        async with _MAKE_LOCK_BY_CHECKOUT_PATH.setdefault(tree, asyncio.Lock()):
            mirror = Path(await self._mirrors(workspace_id).sync())
            resolved = await _resolve(mirror, commit)
            pinned = await pin_config(tree)
            ref = f"{CHECKOUT_REFS}{name}"
            previous = await find_commit(mirror, ref)
            await _write_ref(mirror, ref, resolved, previous)
            try:
                await waited_out(_check_out(mirror, tree, ref, resolved, pinned))
            except BaseException:
                head = _find_head(tree, pinned)
                await waited_out(_settle_ref(mirror, ref, resolved, previous, head))
                raise

    async def make_workroom(self, workspace_id: str, name: str) -> str:
        """Make the empty directory ``name`` among the checkouts, deleting what an earlier orbit
        left under it first, and return its path. Makes of one name take turns."""
        target = self._build_path(workspace_id, name)
        async with _MAKE_LOCK_BY_CHECKOUT_PATH.setdefault(target, asyncio.Lock()):
            await _remove_directory(target)
            await _build_empty(target)
        return str(target)

    async def make_tmp_workroom(self, workspace_id: str, name: str) -> str:
        path = await self.make_workroom(workspace_id, name)
        try:
            await asyncio.to_thread(os.chmod, path, TMP_DIRECTORY)
        except OSError as error:
            message = f"Couldn't open the workroom {path}: {word_os_error(error)}"
            raise TreeFailed(message) from error
        return path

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
            env, start = await _start_reading(
                tree, head, base, _build_read_env(mirror, tree, index)
            )
            names = await _list_changes(tree, start, env, ())
        files = {name: await asyncio.to_thread(_read_changed, tree, name) for name in names}
        return CopyChanges(start, files)

    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        """The files among ``names`` the checkout at ``path`` changed, as :meth:`read_changes`
        tells them, git listing only those paths, each one's size checked before it's read and
        none read past ``max_bytes`` in all, so the work grows with ``names``, not the
        checkout. A name that is a directory, or isn't a path inside the repository, is left out of
        the listing, so it can match only itself and comes back unchanged."""
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        head = await read_git(tree, "rev-parse", "--verify", "HEAD", env=await pin_config(tree))
        mirror = Path(await self._mirrors(workspace_id).sync())
        asked = await _read_copy_files(_keep_file_names, tree, sorted(set(names)))
        with _make_index(tree) as index:
            env, start = await _start_reading(
                tree, head, base, _build_read_env(mirror, tree, index)
            )
            changed = await _list_changes(tree, start, env, asked) if asked else []
        return await _read_asked(tree, start, asked, changed, max_bytes)

    async def read_files_since(
        self, path: str, start: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        """The files among ``names`` the checkout at ``path`` changed since ``start``, as
        :meth:`read_files` reads them, against the mirror as it was last caught up."""
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        mirror = self._mirrors(workspace_id).path
        asked = await _read_copy_files(_keep_file_names, tree, sorted(set(names)))
        with _make_index(tree) as index:
            env = await _start_reading_at(tree, start, _build_read_env(mirror, tree, index))
            changed = await _list_changes(tree, start, env, asked) if asked else []
        return await _read_asked(tree, start, asked, changed, max_bytes)

    async def read_committed_file(
        self, path: str, commit: str, name: str, max_bytes: int
    ) -> str | FilesTooLarge | None:
        """The file ``name`` as ``commit``, which the mirror of the checkout at ``path`` already
        holds, has it, its size checked in the listing before its blob is read."""
        workspace_id, _ = self._split_path(path)
        if not is_repository_path(name):
            return None
        mirror = self._mirrors(workspace_id).path
        listing = ("ls-tree", "-l", "-z", "--full-tree", commit, "--", name)
        entry = _parse_tree_entry(await read_git(mirror, *listing, env=_LITERAL_PATHS))
        if entry is None:
            return None
        blob, size = entry
        if size > max_bytes:
            return FilesTooLarge(size)
        return await read_git(mirror, "cat-file", "blob", blob)

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        workspace_id, name = self._split_path(path)
        tree = self._build_path(workspace_id, name)
        for relative, text in files.items():
            await asyncio.to_thread(_write_checkout_file, tree, Path(relative), text)

    async def read_file_ends(self, path: str, name: str, end_bytes: int) -> FileEnds | None:
        workspace_id, directory = self._split_path(path)
        tree = self._build_path(workspace_id, directory)
        return await asyncio.to_thread(_read_file_ends, tree, Path(name), end_bytes)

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


def _parse_tree_entry(listed: str) -> tuple[str, int] | None:
    meta, _, path = listed.partition("\t")
    if not path:
        return None
    mode, kind, blob, size = meta.split()
    return (blob, int(size)) if kind == "blob" and mode != SYMLINK_MODE else None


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


async def _start_reading(
    tree: Path, head: str, base: str, located: Mapping[str, str]
) -> tuple[dict[str, str], str]:
    env = await _pin_read_env(tree, located)
    start = await read_git(tree, "merge-base", head, base, env=env)
    await read_git(tree, "read-tree", start, env=env)
    return env, start


async def _start_reading_at(tree: Path, start: str, located: Mapping[str, str]) -> dict[str, str]:
    env = await _pin_read_env(tree, located)
    await read_git(tree, "read-tree", start, env=env)
    return env


async def _pin_read_env(tree: Path, located: Mapping[str, str]) -> dict[str, str]:
    drivers = await list_filter_drivers(tree, {**located, **write_pinned_env()})
    return {**located, **write_pinned_env(drivers), "GIT_LITERAL_PATHSPECS": "1"}


async def _list_changes(
    tree: Path, start: str, env: Mapping[str, str], paths: Sequence[str]
) -> list[str]:
    diff = ("diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=dirty", start)
    changed = await read_git(tree, *diff, "--", *paths, env=env)
    others = ("ls-files", "--others", "--exclude-standard", "-z", "--", *paths)
    untracked = await read_git(tree, *others, env=env)
    return sorted({name for name in f"{changed}\0{untracked}".split("\0") if name})


async def _read_asked(
    tree: Path, start: str, asked: Sequence[str], changed: Sequence[str], max_bytes: int
) -> CopyChanges | FilesTooLarge:
    wanted = [found for found in changed if found in asked]
    return await _read_copy_files(_read_bounded, tree, start, wanted, max_bytes)


async def _read_copy_files[**P, R](read: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
    try:
        return await asyncio.to_thread(read, *args, **kwargs)
    except TreeFailed as error:
        raise CopyFileReadFailed(str(error)) from error


def _keep_file_names(tree: Path, names: Iterable[str]) -> tuple[str, ...]:
    return tuple(
        name for name in names if is_repository_path(name) and not _is_changed_dir(tree, name)
    )


def _is_changed_dir(tree: Path, name: str) -> bool:
    with _confine_read_errors(tree, name):
        return is_confined_dir(tree, Path(name))


def _read_bounded(
    tree: Path, start: str, names: Sequence[str], max_bytes: int
) -> CopyChanges | FilesTooLarge:
    size = sum(_measure_changed(tree, name) or 0 for name in names)
    return FilesTooLarge(size) if size > max_bytes else _read_within(tree, start, names, max_bytes)


def _read_within(
    tree: Path, start: str, names: Sequence[str], max_bytes: int
) -> CopyChanges | FilesTooLarge:
    heads = _read_heads(tree, names, max_bytes)
    size = _count_bytes(heads)
    if size > max_bytes:
        return FilesTooLarge(size)
    return CopyChanges(
        start, {name: _decode_changed(tree, name, head) for name, head in heads.items()}
    )


def _read_heads(tree: Path, names: Sequence[str], max_bytes: int) -> dict[str, bytes | None]:
    heads: dict[str, bytes | None] = {}
    for name in names:
        heads[name] = _read_changed_head(tree, name, max_bytes - _count_bytes(heads) + 1)
    return heads


def _count_bytes(heads: Mapping[str, bytes | None]) -> int:
    return sum(len(head) for head in heads.values() if head is not None)


def _measure_changed(tree: Path, name: str) -> int | None:
    with _confine_read_errors(tree, name):
        return measure_confined(tree, Path(name))


def _read_changed_head(tree: Path, name: str, max_bytes: int) -> bytes | None:
    with _confine_read_errors(tree, name):
        return read_confined_head(tree, Path(name), max_bytes)


def _decode_changed(tree: Path, name: str, head: bytes | None) -> str | None:
    with _confine_read_errors(tree, name):
        return None if head is None else head.decode("utf-8")


def _read_changed(tree: Path, name: str) -> str | None:
    with _confine_read_errors(tree, name):
        return read_confined(tree, Path(name))


@contextlib.contextmanager
def _confine_read_errors(tree: Path, name: str) -> Iterator[None]:
    try:
        yield
    except NotOwnFile as error:
        raise TreeFailed(f"{name} in {tree} isn't a regular file of the tree's own.") from error
    except (OSError, UnicodeDecodeError) as error:
        raise TreeFailed(f"Couldn't read {name} in {tree}: {word_error(error)}") from error


def _read_file_ends(tree: Path, relative: Path, end_bytes: int) -> FileEnds | None:
    with confine_checkout_errors(
        tree, relative, lambda reason: f"Couldn't read {relative} in {tree}: {reason}"
    ):
        return read_confined_ends(tree, relative, end_bytes)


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
        await build_in_place(target, ignore_awaited)
    except BuildingDirFailed as error:
        raise TreeFailed(f"Couldn't make {target.parent}: {word_os_error(error.error)}") from error
    except OSError as error:
        raise TreeFailed(f"Couldn't make the workroom {target}: {word_os_error(error)}") from error


async def _clone(mirror: Path, target: Path, commit: str, branch: str | None) -> None:
    await read_git(
        target.parent, "clone", "--quiet", "--shared", "--no-checkout", str(mirror), str(target)
    )
    checking_out = ("--detach", commit) if branch is None else ("-b", branch, commit)
    await read_git(target, "checkout", "--quiet", *checking_out, env=await pin_config(target))
    check_alternates(target)


async def _check_out(
    mirror: Path, tree: Path, ref: str, commit: str, pinned: Mapping[str, str]
) -> None:
    if await find_commit(tree, commit, env=pinned) is None:
        await read_git(tree, "fetch", "--quiet", "--no-tags", str(mirror), ref, env=pinned)
    await read_git(tree, "checkout", "--quiet", "--detach", commit, env=pinned)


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


async def _find_head(tree: Path, pinned: Mapping[str, str]) -> str | None:
    with contextlib.suppress(TreeFailed):
        return await find_commit(tree, "HEAD", env=pinned)
    return None


async def _settle_ref(
    mirror: Path, ref: str, commit: str, previous: str | None, head: Awaitable[str | None]
) -> None:
    if await head != commit:
        await _restore_ref(mirror, ref, commit, previous)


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
