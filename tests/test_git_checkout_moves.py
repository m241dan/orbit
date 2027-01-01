from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.external import git_checkouts
from orbit.agent.external.git_checkouts import ALTERNATES, CHECKOUT_REFS, GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import find_commit
from tests.git_repo import commit_file, git

pytestmark = pytest.mark.usefixtures("git_identity")

LANDED = "landed.txt"


def checkouts_of(repo: Path, state: Path) -> GitCheckouts:
    return GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))


def read_checkout_ref(state: Path) -> str:
    return git(state / "mirrors" / "ws1.git", "rev-parse", f"{CHECKOUT_REFS}checkout-1")


def land(repo: Path) -> str:
    commit_file(repo, LANDED, "landed\n", "Land a task.")
    return git(repo, "rev-parse", "HEAD")


async def test_a_moved_checkout_keeps_its_path_and_holds_the_landed_files(
    repo: Path, state: Path
) -> None:
    checkouts = checkouts_of(repo, state)
    path = await checkouts.make("ws1", git(repo, "rev-parse", "HEAD"), "checkout-1")
    landed = land(repo)

    await checkouts.move(path, landed)

    assert (Path(path) / LANDED).read_text() == "landed\n"
    assert git(Path(path), "status", "--porcelain") == ""
    assert read_checkout_ref(state) == landed


async def test_a_move_git_refuses_leaves_the_checkout_its_files_and_its_ref_as_they_were(
    repo: Path, state: Path
) -> None:
    checkouts = checkouts_of(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = Path(await checkouts.make("ws1", base, "checkout-1"))
    (path / LANDED).write_text("in the way\n")
    landed = land(repo)

    with pytest.raises(TreeFailed, match="untracked working tree files would be overwritten"):
        await checkouts.move(str(path), landed)

    assert git(path, "rev-parse", "HEAD") == base
    assert (path / LANDED).read_text() == "in the way\n"
    assert read_checkout_ref(state) == base


async def test_a_checkout_that_cant_see_the_commit_fetches_it_from_the_mirror(
    repo: Path, state: Path
) -> None:
    checkouts = checkouts_of(repo, state)
    path = Path(await checkouts.make("ws1", git(repo, "rev-parse", "HEAD"), "checkout-1"))
    git(path, "repack", "-a", "-d", "-q")
    (path / ALTERNATES).unlink()
    landed = land(repo)

    await checkouts.move(str(path), landed)

    assert git(path, "rev-parse", "HEAD") == landed
    assert (path / LANDED).read_text() == "landed\n"


async def test_a_refused_move_whose_head_cant_be_read_restores_its_ref(
    repo: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = Path(await checkouts.make("ws1", base, "checkout-1"))
    (path / LANDED).write_text("in the way\n")
    landed = land(repo)

    async def find_commit_blind_to_head(cwd: Path, revision: str, **kwargs: Any) -> str | None:
        if revision == "HEAD":
            raise TreeFailed("git can't tell")
        return await find_commit(cwd, revision, **kwargs)

    monkeypatch.setattr(git_checkouts, "find_commit", find_commit_blind_to_head)

    with pytest.raises(TreeFailed, match="untracked working tree files would be overwritten"):
        await checkouts.move(str(path), landed)

    assert read_checkout_ref(state) == base
