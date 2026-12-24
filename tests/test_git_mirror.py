import asyncio
from pathlib import Path

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.external.git_mirror import GitMirror, find_mirror_path
from tests.git_repo import commit_file, git
from tests.os_errors import DENIED


def refs(mirror: Path) -> set[str]:
    return set(git(mirror, "for-each-ref", "--format=%(refname)").splitlines())


async def test_sync_makes_a_bare_mirror_of_the_branches_and_tags(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "branch", "feature")
    git(repo, "tag", "v1")
    mirror = Path(await GitMirror(tmp_path / "state", "ws1", str(repo)).sync())

    assert mirror == tmp_path / "state" / "mirrors" / "ws1.git"
    assert git(mirror, "rev-parse", "--is-bare-repository") == "true"
    assert refs(mirror) == {"refs/heads/main", "refs/heads/feature", "refs/tags/v1"}
    assert git(mirror, "config", "gc.auto") == "0"
    assert git(mirror, "config", "--get-all", "remote.origin.fetch").splitlines() == [
        "+refs/heads/*:refs/heads/*",
        "+refs/tags/*:refs/tags/*",
    ]


async def test_sync_again_fetches_new_commits_and_prunes_but_keeps_orbit_refs(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "branch", "feature")
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    path = Path(await mirror.sync())
    git(path, "update-ref", "refs/orbit/checkouts/x", "refs/heads/feature")
    commit_file(repo, "b.txt", "two\n", "second")
    git(repo, "branch", "-D", "feature")

    await mirror.sync()

    assert git(path, "rev-parse", "refs/heads/main") == git(repo, "rev-parse", "HEAD")
    assert refs(path) == {"refs/heads/main", "refs/orbit/checkouts/x"}


async def test_sync_refuses_a_workspace_id_that_isnt_one_segment(
    repo: Path, tmp_path: Path
) -> None:
    with pytest.raises(TreeFailed, match="can't name a mirror"):
        await GitMirror(tmp_path / "state", "../x", str(repo)).sync()

    assert not (tmp_path / "state").exists()


async def test_a_mirror_that_cant_be_put_in_place_leaves_nothing_half_made(
    repo: Path, tmp_path: Path
) -> None:
    mirrors = tmp_path / "state" / "mirrors"
    mirrors.mkdir(parents=True)
    (mirrors / "ws1.git").write_text("in the way")

    with pytest.raises(TreeFailed, match="Couldn't make the mirror"):
        await GitMirror(tmp_path / "state", "ws1", str(repo)).sync()

    assert [path.name for path in mirrors.iterdir()] == ["ws1.git"]


async def test_a_mirror_with_nowhere_to_go_raises_tree_failed(repo: Path, tmp_path: Path) -> None:
    (tmp_path / "state").write_text("not a directory")

    with pytest.raises(TreeFailed, match="Couldn't make a mirror in"):
        await GitMirror(tmp_path / "state", "ws1", str(repo)).sync()


async def test_a_mirror_in_a_directory_it_cant_write_names_it_once_with_the_bare_reason(
    repo: Path, tmp_path: Path
) -> None:
    mirrors = tmp_path / "state" / "mirrors"
    mirrors.mkdir(parents=True)
    mirrors.chmod(0o500)
    try:
        with pytest.raises(TreeFailed) as failed:
            await GitMirror(tmp_path / "state", "ws1", str(repo)).sync()
    finally:
        mirrors.chmod(0o700)
    assert str(failed.value) == f"Couldn't make a mirror in {mirrors}: {DENIED}"


async def test_a_failed_fetch_raises_tree_failed(tmp_path: Path) -> None:
    with pytest.raises(TreeFailed, match="git fetch failed"):
        await GitMirror(tmp_path / "state", "ws1", str(tmp_path / "missing")).sync()


async def test_two_syncs_of_a_fresh_mirror_together_both_succeed(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "branch", "feature")
    state = tmp_path / "state"
    first, second = (GitMirror(state, "ws1", str(repo)) for _ in range(2))

    paths = await asyncio.gather(first.sync(), second.sync())

    assert list(paths) == [str(state / "mirrors" / "ws1.git")] * 2
    assert refs(first.path) == {"refs/heads/main", "refs/heads/feature"}


async def test_find_mirror_path_gives_where_the_mirror_is_made(repo: Path, tmp_path: Path) -> None:
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    made = Path(await mirror.sync())

    assert find_mirror_path(tmp_path / "state", "ws1") == mirror.path == made


@pytest.mark.parametrize("workspace_id", ["a/b", "..", "", "."])
def test_find_mirror_path_gives_none_for_an_id_that_isnt_one_segment(
    workspace_id: str, tmp_path: Path
) -> None:
    assert find_mirror_path(tmp_path, workspace_id) is None
