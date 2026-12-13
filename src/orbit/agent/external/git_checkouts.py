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
container stopped.
"""

import asyncio
import contextlib
import shutil
import tempfile
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.habitats import is_path_segment
from orbit.agent.external.confined_files import NotOwnFile, read_confined
from orbit.agent.external.git import git
from orbit.agent.external.git_mirror import GitMirror, run_git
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
# into place, so two makes of one name can't both write its ref.
_LOCKS: dict[Path, asyncio.Lock] = {}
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
PINNED_CONFIG = (
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    ("core.sshCommand", ""),
    ("commit.gpgSign", "false"),
    ("tag.gpgSign", "false"),
    ("gpg.program", "/dev/null"),
    ("gpg.ssh.program", "/dev/null"),
    ("gpg.x509.program", "/dev/null"),
    ("fetch.recurseSubmodules", "false"),
    ("submodule.recurse", "false"),
)
"""The config every git command in a checkout runs with, over everything else's."""
BLANK_FILTER = (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false"))
"""The config, under each filter driver's name, that leaves git nothing of it to run."""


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
    try:
        text = read_confined(path, ALTERNATES)
    except NotOwnFile as error:
        raise TreeFailed(
            f"The checkout {path}'s {ALTERNATES} isn't a file of its own: "
            "it, or a directory above it, is a symlink or isn't what it should be."
        ) from error
    except (OSError, UnicodeDecodeError) as error:
        raise TreeFailed(
            f"Couldn't read {listed}, so {path} isn't a shared checkout: {error}"
        ) from error
    if text is None:
        raise TreeFailed(f"There's no {listed}, so {path} isn't a shared checkout.")
    # A relative path is relative to the checkout's object directory.
    return [listed.parent.parent / line.strip() for line in text.splitlines() if line.strip()]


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
        await run_git(tree, "add", "-A", env=pinned)
        if await _is_nothing_staged(tree, pinned):
            return None
        await run_git(tree, "commit", "-q", "--cleanup=whitespace", "-m", message, env=pinned)
        commit = await run_git(tree, "rev-parse", "HEAD", env=pinned)
        mirror = self._mirrors(workspace_id)
        async with mirror.lock:
            await run_git(mirror.path, "fetch", "--quiet", str(tree), f"+HEAD:{RUN_REFS}{name}")
        return commit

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
            await run_git(mirror, "update-ref", "-d", ref)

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


async def _build(mirror: Path, target: Path, commit: str, branch: str | None) -> None:
    """Make the checkout at ``target`` as ``_clone`` does, in a new hidden directory beside it
    that's renamed into place last and deleted on every other path, cancellation included.

    Raises ``TreeFailed`` when git fails or a directory can't be made or renamed.
    """
    building = _make_building_dir(target)
    try:
        await _clone(mirror, building, commit, branch)
        building.rename(target)
    except OSError as error:
        raise TreeFailed(f"Couldn't make the checkout {target}: {error}") from error
    finally:
        await waited_out(asyncio.to_thread(shutil.rmtree, building, ignore_errors=True))


def _make_building_dir(target: Path) -> Path:
    """A new, empty directory beside ``target`` to build it in, named for it with a leading
    dot and unlike any other.

    Raises ``TreeFailed`` when it can't be made.
    """
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
    except OSError as error:
        raise TreeFailed(f"Couldn't make {target.parent}: {error}") from error


async def _clone(mirror: Path, target: Path, commit: str, branch: str | None) -> None:
    """Clone ``mirror`` into the empty directory ``target``, borrowing its objects, and check
    out ``commit``, detached, or on a new ``branch`` there if given; then check the borrowed
    objects.

    Raises ``TreeFailed`` when git fails.
    """
    await run_git(
        target.parent, "clone", "--quiet", "--shared", "--no-checkout", str(mirror), str(target)
    )
    checking_out = ("--detach", commit) if branch is None else ("-b", branch, commit)
    await run_git(target, "checkout", "--quiet", *checking_out, env=await pin_config(target))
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
    previous = await _read_ref(mirror, ref)
    await _write_ref(mirror, ref, commit, previous)
    try:
        await _build(mirror, target, commit, branch)
    except BaseException:
        await waited_out(_restore_ref(mirror, ref, commit, previous))
        raise


async def _read_ref(mirror: Path, ref: str) -> str | None:
    """The commit ``ref`` names in ``mirror``; ``None`` when there's no such ref."""
    result = await git(mirror, "rev-parse", "--verify", "--quiet", ref)
    return result.text if result.ok else None


async def _write_ref(mirror: Path, ref: str, commit: str, previous: str | None) -> None:
    """Point ``ref`` in ``mirror`` at ``commit``, only if it still names ``previous``, or is
    still absent when that's ``None``; if cancelled, put it back as it was.

    Raises ``TreeFailed`` when git refuses, writing nothing.
    """
    try:
        await run_git(mirror, "update-ref", ref, commit, previous or "")
    except asyncio.CancelledError:
        await waited_out(_restore_ref(mirror, ref, commit, previous))
        raise


async def _restore_ref(mirror: Path, ref: str, commit: str, previous: str | None) -> None:
    """Put ``ref`` in ``mirror`` back at ``previous``, or delete it when that's ``None``, only
    if it still names ``commit``, ignoring a failure, so the error that stopped a make is the
    one raised."""
    restoring = ("-d", ref, commit) if previous is None else (ref, previous, commit)
    with contextlib.suppress(TreeFailed):
        await run_git(mirror, "update-ref", *restoring)


async def _resolve(mirror: Path, commit: str) -> str:
    """The full name of ``commit`` in ``mirror``.

    Raises ``TreeFailed`` when the mirror has no such commit.
    """
    result = await git(mirror, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")
    if not result.ok:
        raise TreeFailed(f"The mirror {mirror} has no commit {commit}.")
    return result.text


async def pin_config(tree: Path) -> dict[str, str]:
    """The environment that pins, for git in the checkout at ``tree``, its hooks, fsmonitor,
    ssh command, signing programs, submodule recursion and every filter driver git's config
    defines off, once its own config is checked.

    Raises ``TreeFailed`` when its ``.git`` isn't a directory of its own, or its config holds
    anything ``git clone`` doesn't write.
    """
    await _check_config(tree)
    drivers = await _list_filter_drivers(tree)
    blanked = [
        (f"filter.{driver}.{key}", value) for driver in drivers for key, value in BLANK_FILTER
    ]
    return _write_config_env([*PINNED_CONFIG, *blanked])


async def _check_config(tree: Path) -> None:
    """Check that the checkout at ``tree`` keeps its own ``.git`` directory, whose config sets
    only what ``git clone`` writes.

    Raises ``TreeFailed`` naming what it found otherwise.
    """
    git_dir = tree / ".git"
    if git_dir.is_symlink() or not git_dir.is_dir() or (git_dir / "commondir").exists():
        raise TreeFailed(f"{tree} isn't a shared checkout: its .git isn't a directory of its own.")
    listed = await run_git(
        tree,
        "config",
        "--local",
        "--list",
        "--name-only",
        "-z",
        env=_write_config_env(PINNED_CONFIG),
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


async def _list_filter_drivers(tree: Path) -> list[str]:
    """The names of the filter drivers git's config defines for the checkout at ``tree``.

    Raises ``TreeFailed`` when git can't tell.
    """
    result = await git(
        tree,
        "config",
        "--name-only",
        "-z",
        "--get-regexp",
        r"^filter\.",
        env=_write_config_env(PINNED_CONFIG),
    )
    if result.status not in (0, 1):
        raise TreeFailed(f"git config failed: {result.message}")
    keys = (name.removeprefix("filter.") for name in result.text.split("\0") if name)
    return sorted({key.rpartition(".")[0] for key in keys})


def _write_config_env(config: Iterable[tuple[str, str]]) -> dict[str, str]:
    """The environment variables that give git ``config``, as command-line config would, even
    for keys ``-c`` can't name."""
    pairs = list(config)
    numbered = (
        item
        for index, (key, value) in enumerate(pairs)
        for item in ((f"GIT_CONFIG_KEY_{index}", key), (f"GIT_CONFIG_VALUE_{index}", value))
    )
    return {"GIT_CONFIG_COUNT": str(len(pairs)), **dict(numbered)}


async def _is_nothing_staged(tree: Path, pinned: Mapping[str, str]) -> bool:
    """Whether nothing is staged in ``tree``, running git with the environment ``pinned``.

    Raises ``TreeFailed`` when git can't tell.
    """
    result = await git(tree, "diff", "--cached", "--quiet", "--no-ext-diff", env=pinned)
    if result.status not in (0, 1):
        raise TreeFailed(f"git diff failed: {result.message}")
    return result.ok


async def _remove_directory(directory: Path) -> None:
    """Delete ``directory`` and all it holds, if it's there, and what an earlier attempt left
    of it. It's moved aside first, so a deletion that stops partway leaves nothing at its path.

    Raises ``TreeFailed`` when it can't.
    """
    try:
        await asyncio.to_thread(_remove_tree, directory)
    except OSError as error:
        raise TreeFailed(f"Couldn't delete {directory}: {error}") from error


def _remove_tree(directory: Path) -> None:
    """Move ``directory`` aside, beside it with a leading dot, and delete it, with what an
    earlier attempt left there; raises ``OSError`` if it can't."""
    tombstone = directory.with_name(f".{directory.name}.dropping")
    if directory.exists():
        shutil.rmtree(tombstone, ignore_errors=True)
        directory.rename(tombstone)
    if tombstone.exists():
        shutil.rmtree(tombstone)
