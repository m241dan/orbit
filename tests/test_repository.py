"""Finding the repository a workspace is in, against real throwaway git repositories."""

from pathlib import Path

import pytest

from orbit.agent.domain.prerequisites import GIT_MISSING_HINT
from orbit.agent.external.git import GitUnavailable
from orbit.agent.external.repository import (
    RepositoryUnreadable,
    find_git_common_dir,
    find_git_place,
    git_top_level,
    has_git_identity,
    in_git_work_tree,
    list_tracked_files,
    orbit_dir,
    workspace_fingerprint,
)
from tests.git_repo import commit_file, git


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    plain = tmp_path / "plain"
    plain.mkdir()
    return plain


def test_in_git_work_tree_tells_repositories_apart(repo: Path, outside: Path) -> None:
    assert in_git_work_tree(str(repo))
    assert not in_git_work_tree(str(outside))


def test_in_git_work_tree_is_false_inside_the_git_directory(repo: Path) -> None:
    assert not in_git_work_tree(str(repo / ".git"))


def test_find_git_place_tells_a_work_tree_a_git_directory_and_outside_apart(
    repo: Path, outside: Path
) -> None:
    assert find_git_place(str(repo)) == "work-tree"
    assert find_git_place(str(repo / ".git")) == "git-directory"
    assert find_git_place(str(outside)) == "outside"


def test_find_git_place_raises_without_git_rather_than_answer(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    with pytest.raises(GitUnavailable) as raised:
        find_git_place(str(repo))
    assert str(raised.value).endswith(f"no such program. {GIT_MISSING_HINT}")


async def test_without_git_nothing_is_found(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    assert not in_git_work_tree(str(repo))
    assert git_top_level(str(repo)) is None
    assert await find_git_common_dir(str(repo)) is None
    assert not has_git_identity(str(repo))
    assert list_tracked_files(str(repo)) is None


def test_the_tracked_files_leave_out_untracked_ones(repo: Path) -> None:
    (repo / "docs").mkdir()
    commit_file(repo, "docs/index.md", "# Bundle\n", "bundle")
    (repo / "new.txt").write_text("untracked\n")
    assert list_tracked_files(str(repo)) == frozenset({"a.txt", "docs/index.md"})


def test_outside_a_repository_no_files_are_tracked(outside: Path) -> None:
    assert list_tracked_files(str(outside)) is None


@pytest.mark.usefixtures("no_git_identity")
def test_a_repository_configured_with_an_identity_has_one(repo: Path) -> None:
    assert has_git_identity(str(repo))


@pytest.mark.usefixtures("no_git_identity")
def test_a_repository_without_user_email_has_no_identity(repo: Path) -> None:
    git(repo, "config", "--unset", "user.email")
    assert not has_git_identity(str(repo))


@pytest.mark.usefixtures("no_git_identity")
def test_an_identity_in_the_environment_counts(monkeypatch: pytest.MonkeyPatch, repo: Path) -> None:
    git(repo, "config", "--unset", "user.email")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "author@example.com")
    assert not has_git_identity(str(repo))
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "committer@example.com")
    assert has_git_identity(str(repo))


def test_git_top_level_is_the_work_trees_root(repo: Path, outside: Path) -> None:
    sub = repo / "sub" / "deeper"
    sub.mkdir(parents=True)
    assert git_top_level(str(sub)) == str(repo.resolve())
    assert git_top_level(str(repo)) == str(repo.resolve())
    assert git_top_level(str(outside)) is None


async def test_the_common_dir_is_the_repositorys_git_directory_from_a_subdirectory(
    repo: Path,
) -> None:
    sub = repo / "sub"
    sub.mkdir()
    assert await find_git_common_dir(str(sub)) == str(repo.resolve() / ".git")


async def test_the_common_dir_of_a_linked_worktree_is_the_main_repositorys(repo: Path) -> None:
    linked = repo.parent / "linked"
    git(repo, "worktree", "add", "-q", str(linked))
    assert await find_git_common_dir(str(linked)) == str(repo.resolve() / ".git")


def test_a_repositorys_fingerprint_is_its_root_commit(repo: Path) -> None:
    root = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "more")
    assert workspace_fingerprint(str(repo)) == f"{root} "


def test_a_repositorys_fingerprint_includes_its_origin(repo: Path) -> None:
    git(repo, "remote", "add", "origin", "https://example.com/repo.git")
    root = git(repo, "rev-parse", "HEAD")
    assert workspace_fingerprint(str(repo)) == f"{root} https://example.com/repo.git"


def test_there_is_no_fingerprint_outside_git_or_before_the_first_commit(
    tmp_path: Path, outside: Path
) -> None:
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    git(fresh, "init", "-q")
    assert workspace_fingerprint(str(outside)) is None
    assert workspace_fingerprint(str(fresh)) is None


def test_orbits_directory_is_in_the_repositorys_git_directory(repo: Path) -> None:
    sub = repo / "sub"
    sub.mkdir()
    assert orbit_dir(str(sub)) == repo.resolve() / ".git" / "orbit"


def test_orbits_directory_from_a_linked_worktree_is_in_the_shared_git_directory(
    repo: Path,
) -> None:
    linked = repo.parent / "linked"
    git(repo, "worktree", "add", "-q", str(linked))
    assert orbit_dir(str(linked)) == repo.resolve() / ".git" / "orbit"


def test_orbits_directory_outside_a_repository_is_in_the_workspace(outside: Path) -> None:
    assert orbit_dir(str(outside)) == outside / ".orbit"


def test_orbits_directory_without_git_inside_a_repository_is_unreadable(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    with pytest.raises(RepositoryUnreadable, match="git"):
        orbit_dir(str(repo))


def test_orbits_directory_with_no_git_on_path_outside_a_repository_is_in_the_workspace(
    monkeypatch: pytest.MonkeyPatch, outside: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    assert orbit_dir(str(outside)) == outside / ".orbit"


def test_orbits_directory_with_no_git_on_path_inside_a_repository_hints_at_installing_it(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    with pytest.raises(RepositoryUnreadable) as unreadable:
        orbit_dir(str(repo))
    assert str(unreadable.value) == (
        f"Git can't find the repository {repo} is in:"
        f" Could not start 'git': no such program. {GIT_MISSING_HINT}"
    )


def test_orbits_directory_in_a_repository_git_cant_read_is_unreadable(outside: Path) -> None:
    (outside / ".git").write_text(f"gitdir: {outside / 'nowhere'}\n")
    sub = outside / "sub"
    sub.mkdir()
    with pytest.raises(RepositoryUnreadable, match=r"not a git repository") as unreadable:
        orbit_dir(str(sub))
    assert str(sub) in str(unreadable.value)
    assert not (sub / ".orbit").exists()


async def test_the_common_dir_is_found_without_blocking(repo: Path, outside: Path) -> None:
    assert await find_git_common_dir(str(repo)) == str(repo.resolve() / ".git")
    assert await find_git_common_dir(str(outside)) is None
    assert await find_git_common_dir(str(outside / "missing")) is None


def test_a_missing_directory_is_not_in_a_repository(outside: Path) -> None:
    missing = outside / "missing"
    assert not in_git_work_tree(str(missing))
    assert orbit_dir(str(missing)) == missing / ".orbit"
