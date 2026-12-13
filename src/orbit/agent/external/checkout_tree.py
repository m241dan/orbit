"""The coder's tree in a shared checkout of the workspace's mirror, when habitats are enabled.

It's the checkout ``coder`` in orbit's state directory (``checkouts/<workspace-id>/coder``), on
the branch ``orbit/coder``, kept between tasks as the worktree is. Its commits land on the base
branch as the worktree's do: rebased onto a moved base in the checkout, then fetched into the
main repository and fast-forwarded there, after which the mirror catches up. Work is never
deleted: changes left behind are stashed in the checkout, and commits that can't be merged stay
on its ``orbit/coder``.

The main repository's history, snapshots and copies are read through a ``GitCoderTree`` over
it, as without habitats. So that its history reads see the checkout's commits before they land,
the checkout's ``orbit/coder`` is fetched into the main repository under ``refs/orbit/coder``
whenever it moves: after a commit, a prepare and a rebase. Every git command in the checkout
runs with its config checked and pinned, as ``GitCheckouts`` runs them.
"""

import asyncio
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from orbit.agent.application.ports import Merge, TreeFailed
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.coder_tree import merge_plan, unmerged_note
from orbit.agent.domain.commits import Commit
from orbit.agent.external.git_checkouts import GitCheckouts, pin_config
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import (
    BRANCH,
    GitCoderTree,
    abort_rebase,
    add_ignores,
    advance_branch,
    catch_up,
    commit_all,
    is_dirty,
    list_untracked,
    merge_without_moving,
    note_stashes,
    put_aside,
    read_ancestry,
    read_git,
    read_tip,
    rebase_onto,
    run_git,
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


class CheckoutCoderTree:
    """The coder's tree in the checkout ``coder`` of the workspace ``workspace_id``, whose
    repository is at ``root``, made from its mirror in ``state_dir``.

    ``setup`` runs in the tree once, then whenever a file it watches changes; ``None`` skips it.
    """

    def __init__(
        self, root: str, workspace_id: str, state_dir: Path | str, setup: Setup | None = None
    ) -> None:
        self._root = Path(root)
        self._workspace_id = workspace_id
        self._main = GitCoderTree(root, setup)
        self._mirror = GitMirror(state_dir, workspace_id, root)
        self._checkouts = GitCheckouts(state_dir, lambda _: self._mirror)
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
        await set_up_tree(self.setup, path, path / STAMP)
        await self._publish(path, env)
        return str(path)

    async def commit(self, message: str) -> bool:
        path, env = await self._open()
        committed = await commit_all(path, message, env)
        if committed:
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
                return await self._land(path, env, base, coder)
        merge = await rebase_onto(path, base, self._base, env)
        await self._publish(path, env)
        return merge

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

    async def tracked_files(self, commit: str) -> list[str]:
        return await self._main.tracked_files(commit)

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
        await asyncio.to_thread(add_ignores, path / EXCLUDE, paths)

    def use_setup(self, setup: Setup | None) -> None:
        self.setup = setup

    async def leftovers(self) -> list[str]:
        found = await self._checkouts.find(self._workspace_id, NAME)
        kept = await self._note_work(Path(found)) if found is not None else []
        # The main repository's notes: the work the worktree held back before habitats were on,
        # and the stale snapshots.
        return [note for note in kept if note] + await self._main.leftovers()

    async def _note_work(self, path: Path) -> list[str | None]:
        """The notes on the commits not yet merged and the stashed work in the checkout at
        ``path``."""
        env = await pin_config(path)
        return [await self._note_unmerged(path, env), await note_stashes(path, env)]

    async def _note_unmerged(self, path: Path, env: Mapping[str, str]) -> str | None:
        """The note on the commits on the checkout's ``orbit/coder`` the base branch lacks;
        none for none, or without a base branch. The checkout fetches only when the base
        branch has moved since it last did, as this runs on every attach."""
        base = await self._main.find_base_branch()
        if base is None:
            return None
        fetched = await run_git(
            path, ("rev-parse", "--verify", "-q", f"refs/remotes/origin/{base}"), env
        )
        if not fetched.ok or fetched.text != await read_tip(self._root, base):
            await self._refresh(path, env)
        count = await read_git(
            path, "rev-list", "--count", f"refs/remotes/origin/{base}..refs/heads/{BRANCH}", env=env
        )
        return unmerged_note(int(count), BRANCH, base)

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

    async def _land(self, path: Path, env: Mapping[str, str], base: str, coder: str) -> Merge:
        """Fetch ``coder``, the tip of the checkout at ``path``, into the main repository and
        fast-forward the base branch from ``base`` to it; once merged, catch the mirror up."""
        assert self._base is not None
        await read_git(self._root, "fetch", "--quiet", str(path), f"refs/heads/{BRANCH}", env=env)
        merge = await advance_branch(self._root, self._base, base, coder, coder)
        if merge.result == "merged":
            await self._mirror.sync()
        return merge

    async def _publish(self, path: Path, env: Mapping[str, str]) -> None:
        """Fetch the checkout at ``path``'s ``orbit/coder`` into the main repository under
        ``refs/orbit/coder``, so the main repository's history reads see its commits."""
        refspec = f"+refs/heads/{BRANCH}:{PUBLISHED}"
        await read_git(self._root, "fetch", "--quiet", str(path), refspec, env=env)

    async def _refresh(self, path: Path, env: Mapping[str, str]) -> None:
        """Catch the mirror up with the main repository, then the checkout at ``path`` with the
        mirror."""
        await self._mirror.sync()
        await read_git(path, "fetch", "--quiet", "origin", env=env)

    async def _open(self) -> tuple[Path, dict[str, str]]:
        """The checkout's path, and the environment its git runs with.

        Raises ``TreeFailed`` when it isn't there, or its config isn't to be trusted.
        """
        found = await self._checkouts.find(self._workspace_id, NAME)
        if found is None:
            raise TreeFailed(f"The coder's checkout of {self._root} isn't there; prepare it first.")
        path = Path(found)
        return path, await pin_config(path)
