"""The git wrappers the coder's worktree, the mirror and the shared checkouts share, against
real throwaway git repositories."""

from pathlib import Path

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.external.git_tree import (
    commit_all,
    find_commit,
    read_git,
    read_git_lines,
    try_git,
)
from tests.git_repo import git


async def test_read_git_lines_gives_the_lines_git_prints_but_for_blank_ones(repo: Path) -> None:
    lines = await read_git_lines(repo, "log", "--format=%s%n", "HEAD")

    assert lines == ["start"]


async def test_read_git_lines_feeds_git_its_input(repo: Path) -> None:
    head = git(repo, "rev-parse", "HEAD")

    lines = await read_git_lines(repo, "rev-list", "--stdin", feed=f"{head}\n".encode())

    assert lines == [head]


async def test_read_git_feeds_git_its_input(repo: Path) -> None:
    head = git(repo, "rev-parse", "HEAD")

    printed = await read_git(repo, "rev-list", "--stdin", feed=f"{head}\n".encode())

    assert printed == head


async def test_read_git_lines_raises_with_gits_message_when_it_fails(repo: Path) -> None:
    with pytest.raises(TreeFailed, match=r"git rev-list failed: .*no-such-ref"):
        await read_git_lines(repo, "rev-list", "no-such-ref")


async def test_find_commit_gives_the_commit_a_present_ref_names(repo: Path) -> None:
    assert await find_commit(repo, "refs/heads/main") == git(repo, "rev-parse", "HEAD")


async def test_find_commit_gives_none_for_a_missing_ref(repo: Path) -> None:
    assert await find_commit(repo, "refs/heads/missing") is None


async def test_find_commit_gives_none_for_a_revision_that_names_no_commit(repo: Path) -> None:
    assert await find_commit(repo, "HEAD^{tree}") is None


async def test_find_commit_passes_its_environment_to_git(repo: Path) -> None:
    env = {"GIT_DIR": str(repo / "nowhere")}

    with pytest.raises(TreeFailed, match="git rev-parse failed"):
        await find_commit(repo, "HEAD", env=env)


async def test_try_git_gives_the_raw_result_of_a_failing_command(repo: Path) -> None:
    result = await try_git(repo, ("rev-parse", "--verify", "no-such-ref"), None)

    assert result.status == 128


async def test_commit_all_runs_no_external_diff_to_tell_whats_staged(
    repo: Path, tmp_path: Path
) -> None:
    marker = tmp_path / "ran"
    external = tmp_path / "external-diff"
    external.write_text(f"#!/bin/sh\ntouch {marker}\nexit 3\n")
    external.chmod(0o755)
    git(repo, "config", "diff.external", str(external))
    git(repo, "config", "diff.trustExitCode", "true")
    (repo / "a.txt").write_text("changed\n")

    assert await commit_all(repo, "Change a")

    assert git(repo, "log", "-1", "--format=%s") == "Change a"
    assert not marker.exists()
