import asyncio
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.external import git_checkouts
from orbit.agent.external.git_checkouts import CHECKOUT_REFS, GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import read_git
from tests.git_repo import commit_file, git

pytestmark = pytest.mark.usefixtures("git_identity")

LANDED = "landed.txt"
BOUND_SECONDS = 30


def checkouts_of(repo: Path, state: Path) -> GitCheckouts:
    return GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))


def read_checkout_ref(state: Path) -> str:
    return git(state / "mirrors" / "ws1.git", "rev-parse", f"{CHECKOUT_REFS}checkout-1")


async def make_local_commit_in_the_way(repo: Path, checkouts: GitCheckouts) -> tuple[Path, str]:
    path = Path(await checkouts.make("ws1", git(repo, "rev-parse", "HEAD"), "checkout-1"))
    commit_file(path, "local.txt", "the agent's own\n", "A commit only the checkout has.")
    (path / LANDED).write_text("in the way\n")
    commit_file(repo, LANDED, "landed\n", "Land a task.")
    return path, git(repo, "rev-parse", "HEAD")


async def test_a_refused_move_from_a_local_commit_restores_the_ref_to_the_old_commit(
    repo: Path, state: Path
) -> None:
    checkouts = checkouts_of(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path, landed = await make_local_commit_in_the_way(repo, checkouts)
    local = git(path, "rev-parse", "HEAD")

    with pytest.raises(TreeFailed, match="untracked working tree files would be overwritten"):
        await checkouts.move(str(path), landed)

    assert git(path, "rev-parse", "HEAD") == local
    assert read_checkout_ref(state) == base


async def test_a_refused_move_from_a_local_commit_cancelled_restores_the_ref_to_the_old_commit(
    repo: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path, landed = await make_local_commit_in_the_way(repo, checkouts)
    local = git(path, "rev-parse", "HEAD")
    reached = asyncio.Event()
    gate = asyncio.Event()

    async def read_git_held(root: Path, *args: str, **kwargs: Any) -> str:
        if args[:1] == ("checkout",) and Path(root) == path:
            reached.set()
            await gate.wait()
        return await read_git(root, *args, **kwargs)

    monkeypatch.setattr(git_checkouts, "read_git", read_git_held)
    moving = asyncio.ensure_future(checkouts.move(str(path), landed))
    await asyncio.wait_for(reached.wait(), BOUND_SECONDS)
    moving.cancel()
    await asyncio.sleep(0)
    gate.set()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(moving, BOUND_SECONDS)
    assert git(path, "rev-parse", "HEAD") == local
    assert read_checkout_ref(state) == base
