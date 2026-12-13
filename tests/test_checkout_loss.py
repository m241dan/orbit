"""What deleting the coder's checkout would lose, as git sees it, against real throwaway
repositories."""

import shutil
from pathlib import Path

import pytest

from orbit.agent.external.checkout_loss import find_checkout_loss
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from tests.git_repo import commit_file, git


@pytest.fixture(autouse=True)
def git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """An identity for commits in checkouts, which a repository's own config doesn't reach."""
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Orbit")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "orbit@example.com")


async def coder_checkout(repo: Path, state: Path) -> Path:
    """The coder's checkout of ``repo``'s ``main``, on ``orbit/coder``, made in ``state``."""
    checkouts = GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))
    return Path(await checkouts.make("ws1", "main", "coder", branch="orbit/coder"))


def mirror_of(state: Path) -> Path:
    return state / "mirrors" / "ws1.git"


async def test_a_clean_coder_checkout_loses_nothing(repo: Path, state: Path) -> None:
    checkout = await coder_checkout(repo, state)

    assert await find_checkout_loss(checkout, repo, mirror_of(state)) == []


async def test_a_checkout_that_isnt_there_loses_nothing(repo: Path, state: Path) -> None:
    assert (
        await find_checkout_loss(state / "checkouts" / "ws1" / "coder", repo, mirror_of(state))
        == []
    )


async def test_uncommitted_changes_and_stashes_are_losses(repo: Path, state: Path) -> None:
    checkout = await coder_checkout(repo, state)
    (checkout / "a.txt").write_text("changed\n")
    git(checkout, "stash", "-q")
    (checkout / "b.txt").write_text("new\n")

    assert await find_checkout_loss(checkout, repo, mirror_of(state)) == [
        "uncommitted changes to 1 file in the coder's checkout",
        "1 stash in the coder's checkout",
    ]


async def test_commits_the_main_repository_lacks_are_losses(repo: Path, state: Path) -> None:
    checkout = await coder_checkout(repo, state)
    commit_file(checkout, "b.txt", "new\n", "more")
    commit_file(checkout, "c.txt", "new\n", "more")

    assert await find_checkout_loss(checkout, repo, mirror_of(state)) == [
        "2 commits on orbit/coder in the coder's checkout not in the repository"
    ]


async def test_commits_only_published_to_the_main_repository_are_still_losses(
    repo: Path, state: Path
) -> None:
    checkout = await coder_checkout(repo, state)
    commit_file(checkout, "b.txt", "new\n", "more")
    git(repo, "fetch", "-q", str(checkout), "+refs/heads/orbit/coder:refs/orbit/coder")

    assert await find_checkout_loss(checkout, repo, mirror_of(state)) == [
        "1 commit on orbit/coder in the coder's checkout not in the repository"
    ]


async def test_commits_landed_on_a_branch_of_the_main_repository_are_no_loss(
    repo: Path, state: Path
) -> None:
    checkout = await coder_checkout(repo, state)
    commit_file(checkout, "b.txt", "new\n", "more")
    git(repo, "fetch", "-q", str(checkout), "+refs/heads/orbit/coder:refs/heads/landed")

    assert await find_checkout_loss(checkout, repo, mirror_of(state)) == []


async def test_with_the_main_repository_gone_commits_past_the_mirror_are_losses(
    repo: Path, state: Path
) -> None:
    checkout = await coder_checkout(repo, state)
    commit_file(checkout, "b.txt", "new\n", "more")
    shutil.rmtree(repo)

    assert await find_checkout_loss(checkout, repo, mirror_of(state)) == [
        "1 commit on orbit/coder in the coder's checkout not in its mirror"
    ]


async def test_a_checkout_without_orbit_coder_loses_only_its_changes(
    repo: Path, state: Path
) -> None:
    checkout = await coder_checkout(repo, state)
    git(checkout, "checkout", "-q", "--detach")
    git(checkout, "branch", "-q", "-D", "orbit/coder")

    assert await find_checkout_loss(checkout, repo, mirror_of(state)) == []


async def test_a_checkout_with_untrusted_config_may_lose_anything(repo: Path, state: Path) -> None:
    checkout = await coder_checkout(repo, state)
    git(checkout, "config", "core.pager", "evil")

    [line] = await find_checkout_loss(checkout, repo, mirror_of(state))

    assert line.startswith("whatever the coder's checkout holds, which can't be checked:")
    assert "core.pager" in line


async def test_a_main_directory_that_isnt_a_repository_may_lose_anything(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    checkout = await coder_checkout(repo, state)
    commit_file(checkout, "b.txt", "new\n", "more")
    plain = tmp_path / "plain"
    plain.mkdir()

    [line] = await find_checkout_loss(checkout, plain, mirror_of(state))

    assert line.startswith("whatever the coder's checkout holds, which can't be checked: git")


async def test_without_a_mirror_every_commit_is_counted_against_the_main_repository(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    checkout = await coder_checkout(repo, state)
    commit_file(checkout, "b.txt", "new\n", "more")

    assert await find_checkout_loss(checkout, repo, tmp_path / "no-mirror.git") == [
        "1 commit on orbit/coder in the coder's checkout not in the repository"
    ]
