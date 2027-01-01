import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.external import git_checkouts
from orbit.agent.external.git_checkouts import CHECKOUT_REFS, GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from tests.git_repo import commit_file, git, git_identity, repo  # noqa: F401

pytestmark = pytest.mark.usefixtures("git_identity")

BOUND = 30


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


async def test_a_move_cancelled_while_git_checks_out_leaves_its_ref_naming_head(
    repo: Path,  # noqa: F811
    state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkouts = GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))
    path = Path(await checkouts.make("ws1", git(repo, "rev-parse", "HEAD"), "checkout-1"))
    commit_file(repo, "landed.txt", "landed\n", "Land a task.")
    landed = git(repo, "rev-parse", "HEAD")

    real_read_git = git_checkouts.read_git
    reached = asyncio.Event()
    gate = asyncio.Event()

    async def held_read_git(root: Path, *args: str, **kwargs: Any) -> str:
        if args[:1] == ("checkout",) and "--detach" in args and Path(root) == path:
            reached.set()
            await gate.wait()
        return await real_read_git(root, *args, **kwargs)

    monkeypatch.setattr(git_checkouts, "read_git", held_read_git)

    moving = asyncio.ensure_future(checkouts.move(str(path), landed))
    await asyncio.wait_for(reached.wait(), BOUND)
    moving.cancel()
    await asyncio.sleep(0)
    gate.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(moving, BOUND)

    head = git(path, "rev-parse", "HEAD")
    ref = git(state / "mirrors" / "ws1.git", "rev-parse", f"{CHECKOUT_REFS}checkout-1")
    assert git(path, "status", "--porcelain") == ""
    assert ref == head, f"the checkout is at {head} but its ref names {ref}"
