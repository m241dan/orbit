import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.external import git_checkouts
from orbit.agent.external.git_checkouts import ALTERNATES, CHECKOUT_REFS, GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import read_git
from tests.git_repo import commit_file, git

pytestmark = pytest.mark.usefixtures("git_identity")

LANDED = "landed.txt"
BOUND_SECONDS = 30


@dataclass(frozen=True)
class HeldGit:
    reached: asyncio.Event
    gate: asyncio.Event


def checkouts_of(repo: Path, state: Path) -> GitCheckouts:
    return GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))


def read_checkout_ref(state: Path) -> str:
    return git(state / "mirrors" / "ws1.git", "rev-parse", f"{CHECKOUT_REFS}checkout-1")


def land(repo: Path) -> str:
    commit_file(repo, LANDED, "landed\n", "Land a task.")
    return git(repo, "rev-parse", "HEAD")


def hold_git(monkeypatch: pytest.MonkeyPatch, tree: Path, command: str) -> HeldGit:
    held = HeldGit(asyncio.Event(), asyncio.Event())

    async def read_git_held(root: Path, *args: str, **kwargs: Any) -> str:
        if args[:1] == (command,) and Path(root) == tree:
            held.reached.set()
            await held.gate.wait()
        return await read_git(root, *args, **kwargs)

    monkeypatch.setattr(git_checkouts, "read_git", read_git_held)
    return held


async def cancel_held_move(checkouts: GitCheckouts, path: Path, commit: str, held: HeldGit) -> None:
    moving = asyncio.ensure_future(checkouts.move(str(path), commit))
    await asyncio.wait_for(held.reached.wait(), BOUND_SECONDS)
    moving.cancel()
    await asyncio.sleep(0)
    held.gate.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(moving, BOUND_SECONDS)


async def test_a_move_cancelled_while_git_checks_out_leaves_its_ref_naming_head(
    repo: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, state)
    path = Path(await checkouts.make("ws1", git(repo, "rev-parse", "HEAD"), "checkout-1"))
    landed = land(repo)
    held = hold_git(monkeypatch, path, "checkout")

    await cancel_held_move(checkouts, path, landed, held)

    assert git(path, "status", "--porcelain") == ""
    assert git(path, "rev-parse", "HEAD") == landed
    assert read_checkout_ref(state) == landed


async def test_a_move_cancelled_while_git_fetches_leaves_its_ref_naming_head(
    repo: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, state)
    path = Path(await checkouts.make("ws1", git(repo, "rev-parse", "HEAD"), "checkout-1"))
    git(path, "repack", "-a", "-d", "-q")
    (path / ALTERNATES).unlink()
    landed = land(repo)
    held = hold_git(monkeypatch, path, "fetch")

    await cancel_held_move(checkouts, path, landed, held)

    assert git(path, "status", "--porcelain") == ""
    assert read_checkout_ref(state) == git(path, "rev-parse", "HEAD")
