"""The coder's tree in a shared checkout of the workspace's mirror, when habitats are enabled.

It's the checkout ``coder`` in orbit's state directory (``checkouts/<workspace-id>/coder``), on
the branch ``orbit/coder``, kept between tasks as the worktree is. Its commits land on the base
branch as the worktree's do: rebased onto a moved base in the checkout, then fetched into the
main repository and fast-forwarded there, after which the mirror catches up. Work is never
deleted: changes left behind are stashed in the checkout, and commits that can't be merged stay
on its ``orbit/coder``, but for those set aside, which stay under their ref in the checkout and,
fetched there, in the main repository.

The main repository's history, snapshots and copies are read through a ``GitCoderTree`` over
it, as without habitats. So that its history reads see the checkout's commits before they land,
the checkout's ``orbit/coder`` is fetched into the main repository under ``refs/orbit/coder``
whenever it moves: after a commit, a prepare and a rebase. Its ``HEAD`` is fetched beside it,
under ``refs/orbit/coder-head``, so the head the tree reports reads there even when the agent
has left the checkout on another branch or detached it. Every git command in the checkout runs
with its config checked and pinned, as ``GitCheckouts`` runs them.
"""

import asyncio
from collections.abc import Collection, Mapping, Sequence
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
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.coder_tree import (
    merge_plan,
    word_stashes_in_checkout,
    word_unmerged_in_checkout,
)
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.exclude_lines import add_exclude_text
from orbit.agent.external.confined_files import read_confined, update_confined, write_confined
from orbit.agent.external.git_checkouts import GitCheckouts, confine_checkout_errors, pin_config
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import (
    BRANCH,
    IGNORE_HEADER,
    LANDED_REF,
    GitCoderTree,
    Landing,
    abort_rebase,
    catch_up,
    commit_all,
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
    read_tip,
    rebase_onto,
    replay_commits,
    restore_commits,
    set_commits_aside,
    set_up_tree,
)

NAME = "coder"
"""The name of the coder's checkout."""
STAMP = Path(".git") / "coder.synced"
"""The record, in the checkout, of the setup last run in it, gone with the checkout."""
EXCLUDE = Path(".git") / "info" / "exclude"
"""The checkout's git exclude file."""
PUBLISHED = f"refs/orbit/{NAME}"
"""The ref, in the main repository, that holds the checkout's ``orbit/coder``."""
PUBLISHED_HEAD = f"refs/orbit/{NAME}-head"
"""The ref, in the main repository, that holds the checkout's ``HEAD``."""
ORIGIN_REFSPEC = "+refs/heads/*:refs/remotes/origin/*"
"""What the checkout fetches from the mirror: its branches, as ``origin``'s."""


class CheckoutCoderTree:
    """The coder's tree in the checkout ``coder`` of the workspace ``workspace_id``, made by
    ``checkouts`` from its ``mirror``, reading the repository's history, snapshots and copies
    through ``main``, the worktree tree over it, whose setup it runs, as that tree's runners do.

    The setup runs in the tree once, then whenever a file it watches changes; ``None`` skips it.
    """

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
        """What sets the tree, and the copies, up."""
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
        await set_up_tree(
            self.setup,
            path,
            partial(read_stamp, path),
            partial(write_stamp, path),
            self._main.setup_runners.tree,
        )
        # Pinned again, as the setup had the checkout to write to, its config included.
        await self._publish(path, await pin_config(path))
        return str(path)

    async def commit(self, message: str) -> bool:
        path, env = await self._open()
        committed = await commit_all(path, message, env)
        # Published even with nothing to commit: the agent may have committed itself, or the
        # last publish failed.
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

    async def show(self, commits: Sequence[str]) -> str:
        return await self._main.show(commits)

    async def messages(self, commits: Sequence[str]) -> list[str]:
        return await self._main.messages(commits)

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        return await self._main.landed_since(commit, until)

    async def changed_files(self, start: str, end: str) -> list[str]:
        return await self._main.changed_files(start, end)

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        return await self._main.list_commits(start, end)

    async def set_aside(self, start: str, end: str) -> SetAside:
        path, env = await self._open()
        # The base may have moved since the checkout last fetched it.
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

    async def snapshot(self, commit: str) -> str:
        return await self._main.snapshot(commit)

    async def drop(self, path: str) -> None:
        await self._main.drop(path)

    async def copy(self, commit: str) -> str:
        return await self._main.copy(commit)

    async def drop_copy(self, path: str) -> None:
        await self._main.drop_copy(path)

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
        # The main repository's notes: the work the worktree held back before habitats were on,
        # and the stale snapshots.
        return [note for note in kept if note] + await self._main.leftovers()

    async def _note_work(self, path: Path) -> list[str | None]:
        """The notes on the commits not yet merged and the stashed work in the checkout at
        ``path``, each naming the checkout."""
        env = await pin_config(path)
        stashed = word_stashes_in_checkout(await count_stashes(path, env), str(path))
        return [await self._note_unmerged(path, env), stashed]

    async def _note_unmerged(self, path: Path, env: Mapping[str, str]) -> str | None:
        """The note on the commits on the checkout's ``orbit/coder`` the base branch lacks;
        none for none, or without a base branch. The checkout fetches only when the base
        branch has moved since it last did, as this runs on every attach."""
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
        """The checkout, made at the base's latest commit on ``orbit/coder`` if it isn't there,
        with any rebase an interrupted run left in it aborted, so its work survives."""
        found = await self._checkouts.find(self._workspace_id, NAME)
        if found is None:
            commit = await self._main.base_commit()
            return Path(await self._checkouts.make(self._workspace_id, commit, NAME, branch=BRANCH))
        path = Path(found)
        await abort_rebase(path, await pin_config(path))
        return path

    async def _clean_base(self, path: Path, env: Mapping[str, str]) -> str:
        """The base branch's tip for the checkout at ``path`` to catch up with, once it can see
        it; empty when there's no base branch or the checkout has changes."""
        if self._base is None or await is_dirty(path, env):
            return ""
        tip = await read_tip(self._root, self._base)
        await self._refresh(path, env)
        return tip

    async def _land(self, landing: Landing) -> Merge:
        """Fetch ``landing``'s commit into the main repository and fast-forward the base branch
        to it, as :func:`land_commit` does; once merged, catch the mirror up."""
        merge = await land_commit(self._root, self._base, landing)
        if merge.result == "merged":
            await self._mirror.sync()
        return merge

    async def _publish(self, path: Path, env: Mapping[str, str]) -> None:
        """Fetch the checkout at ``path``'s ``orbit/coder`` and ``HEAD`` into the main repository
        under ``refs/orbit/coder`` and ``refs/orbit/coder-head``, so the main repository's
        history reads see its commits, wherever the agent left its ``HEAD``."""
        refspecs = (f"+refs/heads/{BRANCH}:{PUBLISHED}", f"+HEAD:{PUBLISHED_HEAD}")
        await read_git(self._root, "fetch", "--quiet", str(path), *refspecs, env=env)

    async def _refresh(self, path: Path, env: Mapping[str, str]) -> None:
        """Catch the mirror up with the main repository, then the checkout at ``path`` with the
        mirror, fetched from its path rather than the checkout's ``origin``, which whatever works
        in the checkout could point anywhere, and into no submodule, whatever the checkout's
        ``.gitmodules`` asks for."""
        mirror = await self._mirror.sync()
        await read_git(
            path, "fetch", "--quiet", "--no-recurse-submodules", mirror, ORIGIN_REFSPEC, env=env
        )

    async def _open(self) -> tuple[Path, dict[str, str]]:
        """The checkout's path, and the environment its git runs with.

        Raises ``TreeFailed`` when it isn't there, or its config isn't to be trusted.
        """
        found = await self._checkouts.find(self._workspace_id, NAME)
        if found is None:
            raise TreeFailed(f"The coder's checkout of {self._root} isn't there; prepare it first.")
        path = Path(found)
        return path, await pin_config(path)


def read_stamp(tree: Path) -> str | None:
    """The digest the setup record in the checkout at ``tree`` holds; none when there isn't one.

    Raises ``TreeFailed`` when it, or a directory above it, isn't its own, or it can't be read.
    """
    with confine_checkout_errors(
        tree, STAMP, lambda error: f"Couldn't read the setup record in {tree / STAMP}: {error}"
    ):
        return read_confined(tree, STAMP)


def write_stamp(tree: Path, digest: str) -> None:
    """Record ``digest`` as the setup last run in the checkout at ``tree``.

    Raises ``TreeFailed`` when the record, or a directory above it, isn't its own, or it can't
    be written.
    """
    with confine_checkout_errors(
        tree, STAMP, lambda error: f"Couldn't record the setup in {tree / STAMP}: {error}"
    ):
        write_confined(tree, STAMP, digest)


def ignore_in(tree: Path, paths: Collection[str]) -> None:
    """Add ``paths`` to the exclude file of the checkout at ``tree`` under orbit's header, once
    each, making it and its directory if they're missing.

    Raises ``TreeFailed`` when it, or a directory above it, isn't its own, or it can't be read
    or written.
    """
    with confine_checkout_errors(
        tree, EXCLUDE, lambda error: f"Couldn't ignore files in {tree / EXCLUDE}: {error}"
    ):
        update_confined(tree, EXCLUDE, partial(add_exclude_text, header=IGNORE_HEADER, paths=paths))
