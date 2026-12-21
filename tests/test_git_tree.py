"""The coder's worktree, against real throwaway git repositories."""

import asyncio
import os
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.commits import Commit, commit_message, has_commit_of_any
from orbit.agent.external import git_tree, whole_files
from orbit.agent.external.clone_loss import clone_loss
from orbit.agent.external.git import GitResult, GitUnavailable
from orbit.agent.external.git import git as run_git
from orbit.agent.external.git_tree import GitCoderTree
from orbit.agent.external.repository import find_git_common_dir
from orbit.protocol import TaskSpec
from tests.git_repo import commit_file, git, init_repo
from tests.loop_quiet import quiet_within
from tests.waiting import eventually


def log(cwd: Path, ref: str = "HEAD") -> list[str]:
    return git(cwd, "log", "--format=%s", ref).splitlines()


async def test_prepare_creates_the_coder_worktree_inside_git(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))

    assert path == repo / ".git" / "orbit" / "coder"
    assert (path / "a.txt").read_text() == "one\n"
    assert git(path, "branch", "--show-current") == "orbit/coder"
    assert git(repo, "status", "--porcelain") == ""  # Invisible to the main checkout.


async def test_prepare_reuses_the_worktree(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    first = await tree.prepare(keep=False)
    (Path(first) / "marker").write_text("x")
    git(Path(first), "add", "marker")
    git(Path(first), "commit", "-q", "-m", "marker")
    assert await tree.prepare(keep=False) == first
    assert (Path(first) / "marker").exists()


async def test_prepare_recreates_a_worktree_deleted_behind_its_back(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    subprocess.run(["rm", "-rf", str(path)], check=True)
    assert await tree.prepare(keep=False) == str(path)
    assert (path / "a.txt").exists()


async def test_leftover_changes_are_stashed_unless_kept(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("half done\n")
    (path / "new.txt").write_text("new\n")

    await tree.prepare(keep=True)
    assert (path / "a.txt").read_text() == "half done\n"

    await tree.prepare(keep=False)
    assert (path / "a.txt").read_text() == "one\n"
    assert not (path / "new.txt").exists()
    assert "orbit: unverified work" in git(repo, "stash", "list")


async def test_the_tree_has_changes_until_they_are_committed(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    assert not await tree.has_changes()

    (path / "b.txt").write_text("two\n")
    assert await tree.has_changes()
    await tree.commit("Add b")
    assert not await tree.has_changes()


async def test_commit_records_the_work_or_reports_there_was_none(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    assert not await tree.commit("nothing")

    (path / "b.txt").write_text("two\n")
    assert await tree.commit("Add b\n\nadded the b file")
    assert log(path)[0] == "Add b"
    assert git(path, "status", "--porcelain") == ""


async def test_a_commit_keeps_heading_lines_whatever_commit_cleanup_says(repo: Path) -> None:
    git(repo, "config", "commit.cleanup", "strip")
    task = TaskSpec(prompt="Add b\n\n# Where\n\nIn b.txt.")
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    assert await tree.commit(commit_message(task, ["Add b"]))

    assert has_commit_of_any(await tree.messages([await tree.head()]), ((task, None),))


async def test_a_failing_commit_raises_with_gits_message(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'hook says no' >&2\nexit 1\n")
    hook.chmod(0o755)
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    with pytest.raises(TreeFailed, match="hook says no"):
        await tree.commit("Add b")


async def test_commit_raises_when_git_cant_tell_whats_staged(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    commit_file(path, "b.txt", "two\n", "Add b")
    before = git(path, "rev-parse", "HEAD")
    tree_id = git(path, "rev-parse", "HEAD^{tree}")
    (repo / ".git" / "objects" / tree_id[:2] / tree_id[2:]).unlink()  # HEAD can't be read.
    (path / "c.txt").write_text("three\n")

    with pytest.raises(TreeFailed, match=r"git diff failed: .*bad tree object"):
        await tree.commit("Add c")
    assert git(path, "rev-parse", "HEAD") == before


async def test_integrate_fast_forwards_the_checked_out_base(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")

    merge = await tree.integrate()
    assert merge.result == "merged"
    assert log(repo)[0] == "Add b"
    assert (repo / "b.txt").read_text() == "two\n"


async def test_integrate_with_nothing_new_is_merged(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    assert (await tree.integrate()).result == "merged"


async def test_a_moved_base_is_rebased_onto_first_then_merged(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    commit_file(repo, "c.txt", "three\n", "user's commit")

    assert (await tree.integrate()).result == "rebased"
    assert log(path)[:2] == ["Add b", "user's commit"]
    assert log(repo)[0] == "user's commit"  # Not merged until verified again.

    assert (await tree.integrate()).result == "merged"
    assert log(repo)[:2] == ["Add b", "user's commit"]


async def test_a_conflicting_base_is_left_alone(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")

    merge = await tree.integrate()
    assert merge.result == "conflict"
    assert "a.txt" in merge.detail
    assert log(path)[0] == "Orbit edits a"
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert git(path, "status", "--porcelain") == ""


async def test_a_rebase_failing_without_conflicts_raises_with_gits_message(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    commit_file(repo, "c.txt", "three\n", "user's commit")
    (path / "c.txt").write_text("in the way\n")

    with pytest.raises(TreeFailed, match=r"(?s)git rebase failed: .*c\.txt") as raised:
        await tree.integrate()
    assert "no rebase in progress" not in str(raised.value)
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert log(path)[0] == "Add b"
    assert (path / "c.txt").read_text() == "in the way\n"


async def test_a_rebase_refused_before_it_starts_raises_with_gits_message(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "c.txt", "three\n", "user's commit")
    hook = repo / ".git" / "hooks" / "pre-rebase"
    hook.write_text("#!/bin/sh\necho refused by the hook\nexit 1\n")
    hook.chmod(0o755)

    refused = r"(?s)git rebase failed: .*refused by the hook"
    with pytest.raises(TreeFailed, match=refused) as raised:
        await tree.integrate()
    assert "no rebase in progress" not in str(raised.value).lower()
    assert git(path, "rev-parse", "HEAD") == before
    assert git(path, "branch", "--show-current") == "orbit/coder"


async def test_a_rebase_is_aborted_even_when_listing_its_conflicts_fails(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    real = run_git

    async def failing_diff(cwd: Path | str, *args: str) -> GitResult:
        if args[0] == "diff":
            return GitResult(128, b"", b"fatal: out of memory")
        return await real(cwd, *args)

    monkeypatch.setattr(git_tree, "git", failing_diff)
    with pytest.raises(TreeFailed, match="out of memory"):
        await tree.integrate()
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert git(path, "rev-parse", "HEAD") == before
    assert git(path, "branch", "--show-current") == "orbit/coder"


async def test_a_rebase_cancelled_while_running_is_aborted(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    real = run_git
    rebasing = asyncio.Event()

    async def hanging_rebase(cwd: Path | str, *args: str) -> GitResult:
        result = await real(cwd, *args)
        if args[0] == "rebase" and "--abort" not in args:
            rebasing.set()  # Stopped at its conflict, as if still running when cancelled.
            await asyncio.Event().wait()
        return result

    monkeypatch.setattr(git_tree, "git", hanging_rebase)
    task = asyncio.create_task(tree.integrate())
    await rebasing.wait()
    assert (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert git(path, "rev-parse", "HEAD") == before
    assert git(path, "status", "--porcelain") == ""


async def test_a_rebase_cancelled_while_handling_its_conflict_is_still_aborted(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    real = run_git
    listing, aborting, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def slow_conflict_handling(cwd: Path | str, *args: str) -> GitResult:
        if args[0] == "diff":
            listing.set()
            await asyncio.Event().wait()
        if args == ("rebase", "--abort"):
            aborting.set()
            await release.wait()
        return await real(cwd, *args)

    monkeypatch.setattr(git_tree, "git", slow_conflict_handling)
    task = asyncio.create_task(tree.integrate())
    await listing.wait()
    task.cancel()
    await aborting.wait()
    task.cancel()  # Again, while it aborts: the abort still finishes.
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert git(path, "rev-parse", "HEAD") == before
    assert git(path, "status", "--porcelain") == ""


async def test_a_failing_abort_doesnt_hide_a_cancelled_rebase(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    rebasing = asyncio.Event()

    async def failing_abort(cwd: Path | str, *args: str) -> GitResult:
        if args == ("rebase", "--abort"):
            return GitResult(128, b"abort failed")
        if args[0] == "rebase":
            rebasing.set()
            await asyncio.Event().wait()
        return await run_git(cwd, *args)

    monkeypatch.setattr(git_tree, "git", failing_abort)
    task = asyncio.create_task(tree.integrate())
    await rebasing.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_a_failing_abort_doesnt_hide_why_the_rebase_failed(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    real = run_git

    async def failing(cwd: Path | str, *args: str) -> GitResult:
        if args[0] == "diff":
            return GitResult(128, b"out of memory")
        if args == ("rebase", "--abort"):
            return GitResult(128, b"abort failed too")
        return await real(cwd, *args)

    monkeypatch.setattr(git_tree, "git", failing)
    with pytest.raises(TreeFailed, match="out of memory"):
        await tree.integrate()


async def test_prepare_aborts_a_rebase_an_earlier_run_left_in_progress(repo: Path) -> None:
    path = Path(await GitCoderTree(str(repo)).prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    git(path, "commit", "-q", "-am", "Orbit edits a")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    interrupted = subprocess.run(["git", "rebase", "-q", "main"], cwd=path, capture_output=True)
    assert interrupted.returncode != 0
    assert (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()

    assert Path(await GitCoderTree(str(repo)).prepare(keep=False)) == path
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert git(path, "branch", "--show-current") == "orbit/coder"
    assert git(path, "rev-parse", "HEAD") == before
    assert log(path)[:2] == ["Orbit edits a", "start"]
    assert git(path, "status", "--porcelain") == ""
    assert git(repo, "stash", "list") == ""


async def test_a_checkout_with_changes_in_the_way_blocks_the_merge(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    (repo / "a.txt").write_text("user's unsaved edit\n")

    merge = await tree.integrate()
    assert merge.result == "blocked"
    assert merge.detail
    assert (repo / "a.txt").read_text() == "user's unsaved edit\n"
    assert log(repo)[0] == "start"

    git(repo, "checkout", "--", "a.txt")
    assert (await tree.integrate()).result == "merged"


async def test_a_base_no_longer_checked_out_is_moved_without_touching_the_checkout(
    repo: Path,
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    git(repo, "checkout", "-q", "-b", "elsewhere")
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")

    assert (await tree.integrate()).result == "merged"
    assert log(repo, "main")[0] == "Add b"
    assert not (repo / "b.txt").exists()


async def test_a_detached_checkout_has_no_base_to_merge_into(repo: Path) -> None:
    git(repo, "checkout", "-q", "--detach")
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    merge = await tree.integrate()
    assert merge.result == "detached"


async def test_a_git_failure_reading_the_checked_out_branch_fails_the_merge_and_moves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    ran = failing_git(monkeypatch, "symbolic-ref")
    with pytest.raises(TreeFailed, match="git symbolic-ref failed: fatal: bad object deadbeef"):
        await tree.integrate()
    assert not [args for args in ran if args[0] in ("merge", "update-ref")]
    assert log(repo, "main")[0] == "start"
    assert git(repo, "status", "--porcelain") == ""


async def test_a_git_failure_reading_the_checked_out_branch_fails_prepare(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    failing_git(monkeypatch, "symbolic-ref")
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git symbolic-ref failed: fatal: bad object deadbeef"):
        await tree.prepare(keep=False)


async def test_symbolic_ref_exiting_1_still_means_a_detached_checkout(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    failing_git(monkeypatch, "symbolic-ref", status=1)
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    merge = await tree.integrate()
    assert merge.result == "detached"
    assert merge.detail == (
        "There's no branch to merge into (detached HEAD); the work is on orbit/coder."
    )


async def test_a_git_failure_checking_for_the_coder_branch_fails_prepare_before_adding_a_tree(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    ran = failing_git(monkeypatch, "rev-parse", "--verify")
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git rev-parse failed: fatal: bad object deadbeef"):
        await tree.prepare(keep=False)
    assert not [args for args in ran if args[:2] == ("worktree", "add")]


async def test_a_git_failure_checking_for_the_coder_branch_fails_leftovers(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    failing_git(monkeypatch, "rev-parse", "--verify")
    with pytest.raises(TreeFailed, match="git rev-parse failed: fatal: bad object deadbeef"):
        await tree.leftovers()


async def test_rev_parse_verify_exiting_1_still_means_a_missing_coder_branch(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    assert await tree.leftovers()
    failing_git(monkeypatch, "rev-parse", "--verify", status=1)
    assert await tree.leftovers() == []


async def test_prepare_catches_up_with_a_base_that_moved_ahead(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    commit_file(repo, "c.txt", "three\n", "user's commit")
    await tree.prepare(keep=False)
    assert log(path)[0] == "user's commit"


async def test_prepare_rebases_unmerged_work_onto_a_moved_base(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    commit_file(repo, "c.txt", "three\n", "user's commit")
    await tree.prepare(keep=False)
    assert log(path)[:2] == ["Add b", "user's commit"]


async def test_prepare_leaves_unmerged_work_that_conflicts_with_the_base(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    await tree.prepare(keep=False)
    assert log(path)[:2] == ["Orbit edits a", "start"]
    assert git(path, "status", "--porcelain") == ""


def failing_git(
    monkeypatch: pytest.MonkeyPatch, *command: str, status: int = 128
) -> list[tuple[str, ...]]:
    """Make the git commands starting with ``command`` exit with ``status``, as on a corrupt
    repository; returns the git commands run."""
    ran: list[tuple[str, ...]] = []

    async def fake(cwd: Path | str, *args: str) -> GitResult:
        ran.append(args)
        if args[: len(command)] == command:
            return GitResult(status, b"", b"fatal: bad object deadbeef\n")
        return await run_git(cwd, *args)

    monkeypatch.setattr(git_tree, "git", fake)
    return ran


def failing_merge_base(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Make ``git merge-base`` fail as on a corrupt repository; returns the git commands run."""
    return failing_git(monkeypatch, "merge-base")


async def test_integrate_raises_when_git_cant_tell_an_ancestor_and_doesnt_rebase(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    ran = failing_merge_base(monkeypatch)
    with pytest.raises(TreeFailed, match="git merge-base failed: fatal: bad object deadbeef"):
        await tree.integrate()
    assert not [args for args in ran if args[0] in ("rebase", "merge", "update-ref")]


async def test_prepare_raises_when_git_cant_tell_an_ancestor_and_doesnt_catch_up(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    commit_file(repo, "c.txt", "three\n", "user's commit")
    ran = failing_merge_base(monkeypatch)
    with pytest.raises(TreeFailed, match="git merge-base failed: fatal: bad object deadbeef"):
        await tree.prepare(keep=False)
    assert not [args for args in ran if args[0] in ("rebase", "merge")]


def warning_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every git command warn on stderr, as a misconfigured repository can."""

    async def fake(cwd: Path | str, *args: str) -> GitResult:
        result = await run_git(cwd, *args)
        return GitResult(result.status, result.output, b"warning: noise\n" + result.errors)

    monkeypatch.setattr(git_tree, "git", fake)


async def test_a_git_warning_doesnt_change_what_the_tree_reads(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    warning_git(monkeypatch)
    assert not await tree.has_changes()  # Clean, so not dirty despite the warning.
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    (repo / "a.txt").write_text("in the way\n")
    await tree.integrate()
    assert await tree.head() == git(path, "rev-parse", "HEAD")
    assert await tree.untracked() == frozenset()
    assert await tree.leftovers() == ["1 commit on orbit/coder not yet merged into main."]


async def test_a_failing_command_still_raises_with_gits_message_beside_a_warning(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    warning_git(monkeypatch)
    with pytest.raises(TreeFailed, match=r"git show failed: warning: noise\nfatal:"):
        await tree.show(["no-such-commit"])


async def test_a_tag_named_like_the_coder_branch_doesnt_change_the_leftovers(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    git(repo, "tag", "orbit/coder", "main")  # Behind the branch, so it would count none.
    assert await tree.leftovers() == ["1 commit on orbit/coder not yet merged into main."]


def counting_setup(repo: Path, watch: tuple[str, ...] = ()) -> tuple[Setup, Path]:
    """A setup that appends an ``x`` to a file outside the repository each time it runs."""
    runs = repo.parent / "setup-runs"
    command = (sys.executable, "-c", f"open({str(runs)!r}, 'a').write('x')")
    return Setup(command=command, watch=watch), runs


async def test_setup_reruns_only_when_a_watched_file_changes(repo: Path) -> None:
    commit_file(repo, "uv.lock", "v1\n", "lock")
    setup, runs = counting_setup(repo, watch=("uv.lock",))
    tree = GitCoderTree(str(repo), setup=setup)

    await tree.prepare(keep=False)
    await tree.prepare(keep=False)
    assert runs.read_text() == "x"

    commit_file(repo, "a.txt", "two\n", "unwatched change")
    await tree.prepare(keep=False)
    assert runs.read_text() == "x"

    commit_file(repo, "uv.lock", "v2\n", "lock changed")
    await tree.prepare(keep=False)
    assert runs.read_text() == "xx"


async def test_any_of_several_watched_files_changing_reruns_setup(repo: Path) -> None:
    commit_file(repo, "uv.lock", "v1\n", "lock")
    setup, runs = counting_setup(repo, watch=("uv.lock", "deps/extra.txt"))
    tree = GitCoderTree(str(repo), setup=setup)
    await tree.prepare(keep=False)
    assert runs.read_text() == "x"

    (repo / "deps").mkdir()
    commit_file(repo, "deps/extra.txt", "pin\n", "a watched file appears")
    await tree.prepare(keep=False)
    assert runs.read_text() == "xx"


async def test_setup_without_watched_files_runs_once(repo: Path) -> None:
    setup, runs = counting_setup(repo)
    tree = GitCoderTree(str(repo), setup=setup)
    await tree.prepare(keep=False)
    commit_file(repo, "uv.lock", "v1\n", "lock")
    await tree.prepare(keep=False)
    assert runs.read_text() == "x"


async def test_a_changed_setup_command_runs_again(repo: Path) -> None:
    setup, runs = counting_setup(repo)
    await GitCoderTree(str(repo), setup=setup).prepare(keep=False)
    other = Setup(command=(*setup.command, "again"))
    await GitCoderTree(str(repo), setup=other).prepare(keep=False)
    assert runs.read_text() == "xx"


async def test_a_failing_setup_raises_and_runs_again_next_time(repo: Path) -> None:
    command = (sys.executable, "-c", "import sys; print('no network'); sys.exit(1)")
    tree = GitCoderTree(str(repo), setup=Setup(command=command))
    with pytest.raises(TreeFailed, match="no network"):
        await tree.prepare(keep=False)
    with pytest.raises(TreeFailed, match="no network"):
        await tree.prepare(keep=False)


async def test_setup_checks_its_files_off_the_event_loops_thread(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit_file(repo, "uv.lock", "v1\n", "lock")
    setup, runs = counting_setup(repo, watch=("uv.lock",))
    threads: list[threading.Thread] = []
    real_read_bytes, real_read, real_write = (
        Path.read_bytes,
        Path.read_text,
        whole_files.write_whole,
    )

    def read_bytes(self: Path) -> bytes:
        if self.name == "uv.lock":
            threads.append(threading.current_thread())
        return real_read_bytes(self)

    def read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.name == "coder.synced":
            threads.append(threading.current_thread())
        return real_read(self, *args, **kwargs)

    def write_whole(path: Path, text: str) -> None:
        if path.name == "coder.synced":
            threads.append(threading.current_thread())
        real_write(path, text)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(git_tree, "write_whole", write_whole)
    tree = GitCoderTree(str(repo), setup=setup)
    await tree.prepare(keep=False)
    await tree.prepare(keep=False)

    assert runs.read_text() == "x"
    # Two reads of the watched file, two of the stamp (the first finds none), one write.
    assert len(threads) == 5
    assert threading.current_thread() not in threads


async def test_without_setup_nothing_runs(repo: Path) -> None:
    commit_file(repo, "uv.lock", "v1\n", "lock")
    path = Path(await GitCoderTree(str(repo)).prepare(keep=False))
    assert not (path.parent / "coder.synced").exists()


async def test_leftovers_report_unmerged_commits_and_stashed_work(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    assert await tree.leftovers() == []
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("orbit\n")
    await tree.commit("Orbit edits a")
    (repo / "a.txt").write_text("in the way\n")
    await tree.integrate()
    (path / "b.txt").write_text("half done\n")
    await tree.prepare(keep=False)

    notes = await tree.leftovers()
    assert len(notes) == 2
    assert "1 commit" in notes[0] and "orbit/coder" in notes[0]
    assert "stash" in notes[1]


def test_outside_a_repository_prepare_fails(tmp_path: Path) -> None:
    with pytest.raises(TreeFailed, match="git"):
        asyncio.run(GitCoderTree(str(tmp_path)).prepare(keep=False))


async def test_no_leftovers_once_everything_is_merged(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    await tree.integrate()
    assert await tree.leftovers() == []


async def test_head_is_the_trees_latest_commit(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    assert await tree.head() == git(path, "rev-parse", "HEAD")


async def test_head_before_the_coder_tree_exists_raises_a_tree_failure(repo: Path) -> None:
    # git can't run in a directory that isn't there; callers expect a TreeFailed, not an OSError.
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"there.s no directory .*coder to run it in"):
        await tree.head()


async def test_base_commit_is_the_checkouts_head_before_the_tree_is_prepared(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    assert await tree.base_commit() == git(repo, "rev-parse", "HEAD")
    assert not (repo / ".git" / "orbit" / "coder").exists()


async def test_base_commit_follows_the_base_branch(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    commit_file(repo, "c.txt", "three\n", "user's commit")
    assert await tree.base_commit() == git(repo, "rev-parse", "main")
    assert await tree.base_commit() != git(path, "rev-parse", "HEAD")  # The tree lags behind.


async def test_base_commit_on_a_detached_checkout_is_its_head(repo: Path) -> None:
    git(repo, "checkout", "-q", "--detach")
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    assert await tree.base_commit() == git(repo, "rev-parse", "HEAD")


async def test_show_gives_each_commits_message_and_diff(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    first = await tree.head()
    (path / "c.txt").write_text("three\n")
    await tree.commit("Add c")
    shown = await tree.show([first, await tree.head()])
    assert shown.index("Add b") < shown.index("+two") < shown.index("Add c") < shown.index("+three")


async def test_messages_gives_each_commits_whole_message_in_the_order_asked(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b\n\nPlan: docs/x.md\n\nAdd it.")
    first = await tree.head()
    (path / "c.txt").write_text("three\n")
    await tree.commit("Add c")
    messages = await tree.messages([await tree.head(), first])
    assert messages == ["Add c", "Add b\n\nPlan: docs/x.md\n\nAdd it."]


async def test_messages_of_no_commits_is_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    assert await tree.messages([]) == []


async def test_messages_of_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    with pytest.raises(TreeFailed, match="git show failed"):
        await tree.messages(["0" * 40])


async def test_landed_since_gives_the_subjects_on_the_base_after_a_commit_oldest_first(
    repo: Path,
) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    reviewed = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add B")
    commit_file(repo, "c.txt", "three\n", "Add C")
    assert await tree.landed_since(reviewed) == ["Add B", "Add C"]


async def test_landed_since_the_base_commit_is_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    assert await tree.landed_since(await tree.base_commit()) == []


async def test_landed_since_leaves_out_commits_not_on_the_base(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    reviewed = git(repo, "rev-parse", "HEAD")
    (path / "b.txt").write_text("two\n")
    await tree.commit("Unmerged work")
    commit_file(repo, "c.txt", "three\n", "Add C")
    assert await tree.landed_since(reviewed) == ["Add C"]


async def test_landed_since_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git log failed"):
        await tree.landed_since("0" * 40)


async def test_landed_since_up_to_a_commit_gives_the_subjects_between_oldest_first(
    repo: Path,
) -> None:
    tree = GitCoderTree(str(repo))
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add B")
    commit_file(repo, "c.txt", "three\n", "Add C")
    end = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "d.txt", "four\n", "Add D")
    assert await tree.landed_since(start, end) == ["Add B", "Add C"]


async def test_list_commits_gives_the_commits_between_with_their_subjects_oldest_first(
    repo: Path,
) -> None:
    tree = GitCoderTree(str(repo))
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add B\n\nWith a body.")
    second = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "c.txt", "three\n", "Add C")
    end = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "d.txt", "four\n", "Add D")
    assert await tree.list_commits(start, end) == [Commit(second, "Add B"), Commit(end, "Add C")]


async def test_list_commits_between_a_commit_and_itself_is_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    head = git(repo, "rev-parse", "HEAD")
    assert await tree.list_commits(head, head) == []


async def test_changed_files_gives_the_paths_the_commits_between_changed(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add B")
    (repo / "src").mkdir()
    commit_file(repo, "src/c d\u00e9.py", "three\n", "Add C")
    commit_file(repo, "b.txt", "two again\n", "Change B")
    end = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "d.txt", "four\n", "Add D")
    assert sorted(await tree.changed_files(start, end)) == ["b.txt", "src/c d\u00e9.py"]


async def test_changed_files_between_a_commit_and_itself_is_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    head = git(repo, "rev-parse", "HEAD")
    assert await tree.changed_files(head, head) == []


async def test_changed_files_leaves_out_what_changed_only_on_the_starts_side(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    git(repo, "checkout", "-q", "-b", "side")
    commit_file(repo, "side.txt", "aside\n", "Add side")
    start = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    commit_file(repo, "b.txt", "two\n", "Add B")
    assert await tree.changed_files(start, git(repo, "rev-parse", "HEAD")) == ["b.txt"]


async def test_changed_files_lists_both_paths_of_a_move_whatever_renames_git_detects(
    repo: Path,
) -> None:
    git(repo, "config", "diff.renames", "copies")
    tree = GitCoderTree(str(repo))
    start = git(repo, "rev-parse", "HEAD")
    git(repo, "mv", "a.txt", "b.txt")
    git(repo, "commit", "-q", "-m", "Move A")
    assert sorted(await tree.changed_files(start, git(repo, "rev-parse", "HEAD"))) == [
        "a.txt",
        "b.txt",
    ]


async def test_changed_files_lists_a_submodule_git_is_set_to_ignore(repo: Path) -> None:
    git(repo, "config", "diff.ignoreSubmodules", "all")
    tree = GitCoderTree(str(repo))
    start = git(repo, "rev-parse", "HEAD")
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{start},sub")
    git(repo, "commit", "-q", "-m", "Add a submodule")
    assert await tree.changed_files(start, git(repo, "rev-parse", "HEAD")) == ["sub"]


async def test_changed_files_lists_paths_from_the_root_from_a_tree_in_a_subdirectory(
    repo: Path,
) -> None:
    git(repo, "config", "diff.relative", "true")
    (repo / "docs").mkdir()
    commit_file(repo, "docs/plan.md", "plan\n", "Add the plan")
    tree = GitCoderTree(str(repo / "docs"))
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "docs/plan.md", "plan again\n", "Change the plan")
    commit_file(repo, "b.txt", "two\n", "Add B")
    assert sorted(await tree.changed_files(start, git(repo, "rev-parse", "HEAD"))) == [
        "b.txt",
        "docs/plan.md",
    ]


async def test_changed_files_from_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git diff failed"):
        await tree.changed_files("0" * 40, git(repo, "rev-parse", "HEAD"))


async def test_tracked_files_gives_the_paths_git_tracks_at_a_commit(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    (repo / "src").mkdir()
    commit_file(repo, "src/c d\u00e9.py", "three\n", "Add C")
    commit = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "d.txt", "four\n", "Add D")
    git(repo, "rm", "-q", "a.txt")
    git(repo, "commit", "-q", "-m", "Remove A")
    (repo / "untracked.py").write_text("five\n")
    assert sorted(await tree.tracked_files(commit)) == ["a.txt", "src/c d\u00e9.py"]


async def test_tracked_files_are_the_whole_trees_from_a_subdirectory(repo: Path) -> None:
    (repo / "src").mkdir()
    commit_file(repo, "src/c.py", "three\n", "Add C")
    tree = GitCoderTree(str(repo / "src"))
    assert sorted(await tree.tracked_files("HEAD")) == ["a.txt", "src/c.py"]


async def test_tracked_files_at_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await tree.tracked_files("0" * 40)


async def test_find_tracked_answers_of_the_commit_not_later_ones(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    commit = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add B")
    git(repo, "rm", "-q", "a.txt")
    git(repo, "commit", "-q", "-m", "Remove A")
    assert await tree.find_tracked(commit, ["a.txt", "b.txt"]) == {"a.txt"}


async def test_find_tracked_answers_from_the_root_in_a_subdirectory(repo: Path) -> None:
    (repo / "src").mkdir()
    commit_file(repo, "src/c.py", "three\n", "Add C")
    tree = GitCoderTree(str(repo / "src"))
    assert await tree.find_tracked("HEAD", ["a.txt", "c.py", "src/c.py"]) == {"a.txt", "src/c.py"}


async def test_find_tracked_answers_of_more_paths_than_one_listing_asks(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    commit_file(repo, "z.txt", "last\n", "Add Z")
    asked = [f"missing-{n:04}.txt" for n in range(1200)]
    assert await tree.find_tracked("HEAD", ["a.txt", *asked, "z.txt"]) == {"a.txt", "z.txt"}


async def test_find_tracked_at_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await tree.find_tracked("0" * 40, ["a.txt"])


async def test_blob_ids_are_those_of_every_file_tracked_at_the_commit(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    (repo / "src").mkdir()
    names = ("src/c d\u00e9[1].txt", "src/two\nlines.txt")
    for name in names:
        commit_file(repo, name, f"{name}\n", f"Add {len(name)}")
    commit = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "changed\n", "Change A")
    (repo / "untracked.txt").write_text("five\n")
    blobs = await tree.read_blob_ids(commit)
    assert blobs == {path: git(repo, "rev-parse", f"{commit}:{path}") for path in ("a.txt", *names)}


async def test_blob_ids_are_the_whole_trees_from_a_subdirectory(repo: Path) -> None:
    (repo / "src").mkdir()
    commit_file(repo, "src/c.py", "three\n", "Add C")
    tree = GitCoderTree(str(repo / "src"))
    assert sorted(await tree.read_blob_ids("HEAD")) == ["a.txt", "src/c.py"]


async def test_blob_ids_at_an_unknown_commit_fail(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await tree.read_blob_ids("0" * 40)


async def test_read_files_gives_the_texts_at_the_commit_not_later_ones(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    (repo / "docs").mkdir()
    commit_file(repo, "docs/c d\u00e9.md", "---\ntype: concept\n---\n", "Add C")
    commit = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "docs/c d\u00e9.md", "changed\n", "Change C")
    read = await tree.read_files(commit, ["docs/c d\u00e9.md", "a.txt"])
    assert read == {"docs/c d\u00e9.md": "---\ntype: concept\n---", "a.txt": "one"}


async def test_read_files_keeps_blank_lines_and_non_ascii_text(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    commit_file(repo, "b.md", "# B\n\n\nd\u00e9j\u00e0 vu \u2014 \u65e5\u672c\n\n", "Add B")
    read = await tree.read_files("HEAD", ["b.md", "a.txt"])
    assert read == {"b.md": "# B\n\n\nd\u00e9j\u00e0 vu \u2014 \u65e5\u672c", "a.txt": "one"}


async def test_read_files_feeds_cat_file_one_line_per_name_without_z(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    # Git before 2.38 knows no ``cat-file -z``; this one refuses it as they do.
    tree = GitCoderTree(str(repo))
    calls: list[tuple[tuple[str, ...], bytes | None]] = []

    async def old_git(
        cwd: Path | str, *args: str, feed: bytes | None = None, env: object = None
    ) -> GitResult:
        calls.append((args, feed))
        if args[0] == "cat-file" and "-z" in args:
            return GitResult(129, b"", b"error: unknown switch `z'")
        return await run_git(cwd, *args, feed=feed)

    monkeypatch.setattr(git_tree, "git", old_git)
    assert await tree.read_files("HEAD", ["a.txt"]) == {"a.txt": "one"}
    assert calls == [(("cat-file", "--batch"), b"HEAD:a.txt\n")]


@pytest.mark.parametrize("path", ["a\nb.md", "a\rb.md"])
async def test_read_files_refuses_a_path_with_a_line_break_before_running_git(
    monkeypatch: pytest.MonkeyPatch, repo: Path, path: str
) -> None:
    tree = GitCoderTree(str(repo))
    calls: list[tuple[str, ...]] = []

    async def recorded(
        cwd: Path | str, *args: str, feed: bytes | None = None, env: object = None
    ) -> GitResult:
        calls.append(args)
        return await run_git(cwd, *args, feed=feed)

    monkeypatch.setattr(git_tree, "git", recorded)
    with pytest.raises(
        TreeFailed, match=re.escape(f"can't read {path!r}: its name holds a line break")
    ):
        await tree.read_files("HEAD", ["a.txt", path])
    assert calls == []


async def test_read_files_of_a_path_missing_at_the_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"git cat-file failed to read HEAD:b\.md: .*missing"):
        await tree.read_files("HEAD", ["a.txt", "b.md"])


async def test_read_files_at_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"git cat-file failed to read 0+:a\.txt: .*missing"):
        await tree.read_files("0" * 40, ["a.txt"])


async def test_read_files_is_from_the_repositorys_root_from_a_subdirectory(repo: Path) -> None:
    (repo / "src").mkdir()
    commit_file(repo, "src/c.py", "three\n", "Add C")
    tree = GitCoderTree(str(repo / "src"))
    assert await tree.read_files("HEAD", ["a.txt"]) == {"a.txt": "one"}


async def test_read_files_of_a_directory_fails(repo: Path) -> None:
    (repo / "src").mkdir()
    commit_file(repo, "src/c.py", "three\n", "Add C")
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"git cat-file failed to read HEAD:src: .* tree "):
        await tree.read_files("HEAD", ["src", "a.txt"])


async def test_read_files_outside_a_repository_fails(tmp_path: Path) -> None:
    tree = GitCoderTree(str(tmp_path))
    with pytest.raises(TreeFailed, match=r"git cat-file failed: .*not a git repository"):
        await tree.read_files("HEAD", ["a.txt"])


async def test_a_snapshot_is_a_detached_tree_at_the_commit_until_dropped(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")
    commit = await tree.head()
    (path / "c.txt").write_text("three\n")
    await tree.commit("Add c")

    snapshot = Path(await tree.snapshot(commit))
    assert snapshot.parent == repo / ".git" / "orbit"
    assert (snapshot / "b.txt").exists() and not (snapshot / "c.txt").exists()
    assert git(snapshot, "rev-parse", "HEAD") == commit
    assert git(snapshot, "branch", "--show-current") == ""

    await tree.drop(str(snapshot))
    assert not snapshot.exists()
    assert str(snapshot) not in git(repo, "worktree", "list")


async def test_a_locked_snapshot_is_dropped(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    snapshot = Path(await tree.snapshot("HEAD"))
    git(repo, "worktree", "lock", str(snapshot))

    await tree.drop(str(snapshot))
    assert not snapshot.exists()
    assert str(snapshot) not in git(repo, "worktree", "list")
    assert await tree.leftovers() == []


async def test_two_snapshots_of_one_commit_are_separate(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    commit = await tree.head()
    first, second = await tree.snapshot(commit), await tree.snapshot(commit)
    assert first != second


async def test_a_snapshot_of_head_is_the_base_before_the_coder_tree_exists(repo: Path) -> None:
    # As the startup check takes it: orbit has only just started.
    tree = GitCoderTree(str(repo))
    snapshot = Path(await tree.snapshot("HEAD"))
    assert git(snapshot, "rev-parse", "HEAD") == git(repo, "rev-parse", "HEAD")
    await tree.drop(str(snapshot))
    assert not snapshot.exists()


async def test_a_snapshot_is_named_for_its_commit_not_the_ref(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    snapshot = Path(await tree.snapshot("HEAD"))
    assert snapshot.name.startswith(f"snapshot-{git(repo, 'rev-parse', 'HEAD')[:12]}-")
    await tree.drop(str(snapshot))


async def test_a_snapshot_of_a_missing_commit_fails_and_leaves_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="'no-such-commit' names no commit"):
        await tree.snapshot("no-such-commit")
    assert await tree.leftovers() == []


def snapshot_dirs(repo: Path) -> list[Path]:
    return list((repo / ".git" / "orbit").glob("snapshot-*"))


ONE_LEFT = (
    "1 snapshot worktree left in .git/orbit by earlier runs; remove them with git worktree remove."
)
"""What :meth:`GitCoderTree.leftovers` says of one snapshot directory it didn't make."""


def held_mkdtemp(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[threading.Event, threading.Event, threading.Event]:
    """Have making a temporary directory set ``making``, wait for ``release`` to be set, then
    set ``made`` once it's made; returns ``making``, ``release`` and ``made``."""
    real = tempfile.mkdtemp
    making, release, made = threading.Event(), threading.Event(), threading.Event()

    def blocking(prefix: str, dir: Path) -> str:
        making.set()
        release.wait()
        path = real(prefix=prefix, dir=dir)
        made.set()
        return path

    monkeypatch.setattr(tempfile, "mkdtemp", blocking)
    return making, release, made


def failing_add(
    monkeypatch: pytest.MonkeyPatch, *, after: bool, lock: bool = False
) -> Callable[..., Awaitable[GitResult]]:
    """Make ``git worktree add`` fail, before running or ``after`` it has made the tree,
    which it can ``lock`` first, as git leaves a half-made one; returns the git that does."""
    real = run_git

    async def fake(cwd: Path | str, *args: str) -> GitResult:
        if args[:2] != ("worktree", "add"):
            return await real(cwd, *args)
        if after:
            assert (await real(cwd, *args)).ok
        if lock:
            assert (await real(cwd, "worktree", "lock", args[-2])).ok
        return GitResult(128, b"", b"fatal: index.lock exists")

    monkeypatch.setattr(git_tree, "git", fake)
    return fake


@pytest.mark.parametrize("after", [False, True])
async def test_a_failed_snapshot_leaves_no_directory_or_worktree(
    monkeypatch: pytest.MonkeyPatch, repo: Path, after: bool
) -> None:
    failing_add(monkeypatch, after=after)
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"index\.lock"):
        await tree.snapshot("HEAD")
    assert snapshot_dirs(repo) == []
    assert "snapshot-" not in git(repo, "worktree", "list")
    assert await GitCoderTree(str(repo)).leftovers() == []


async def test_a_failed_snapshot_left_locked_is_unregistered(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    failing_add(monkeypatch, after=True, lock=True)
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"index\.lock"):
        await tree.snapshot("HEAD")
    assert snapshot_dirs(repo) == []
    assert "snapshot-" not in git(repo, "worktree", "list", "--porcelain")
    assert list((repo / ".git" / "worktrees").glob("snapshot-*")) == []
    assert await GitCoderTree(str(repo)).leftovers() == []


async def test_a_failing_cleanup_doesnt_hide_why_the_snapshot_failed(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    real = failing_add(monkeypatch, after=False)

    async def no_remove(cwd: Path | str, *args: str) -> GitResult:
        if args[:2] == ("worktree", "remove"):
            raise GitUnavailable("git worktree failed to start")
        return await real(cwd, *args)

    monkeypatch.setattr(git_tree, "git", no_remove)
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"index\.lock"):
        await tree.snapshot("HEAD")
    assert snapshot_dirs(repo) == [] and await tree.leftovers() == []


async def test_an_unremovable_snapshot_directory_doesnt_hide_why_the_snapshot_failed(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    real = run_git

    async def locking_add(cwd: Path | str, *args: str) -> GitResult:
        if args[:2] == ("worktree", "add"):
            Path(args[-2]).parent.chmod(0o555)
            return GitResult(128, b"", b"fatal: index.lock exists")
        return await real(cwd, *args)

    monkeypatch.setattr(git_tree, "git", locking_add)
    tree = GitCoderTree(str(repo))
    try:
        with pytest.raises(TreeFailed, match=r"index\.lock"):
            await tree.snapshot("HEAD")
    finally:
        (repo / ".git" / "orbit").chmod(0o755)
    assert len(snapshot_dirs(repo)) == 1
    assert await tree.leftovers() == [ONE_LEFT]  # Forgotten, so reported for removal.


async def test_a_snapshot_whose_directory_cant_be_made_raises(repo: Path) -> None:
    orbit = repo / ".git" / "orbit"
    orbit.mkdir()
    orbit.chmod(0o555)
    tree = GitCoderTree(str(repo))
    try:
        with pytest.raises(TreeFailed, match="Couldn't make a snapshot directory"):
            await tree.snapshot("HEAD")
    finally:
        orbit.chmod(0o755)
    assert snapshot_dirs(repo) == [] and await tree.leftovers() == []


async def test_snapshots_that_cant_be_listed_raise(repo: Path) -> None:
    orbit = repo / ".git" / "orbit"
    orbit.mkdir()
    orbit.chmod(0o000)
    try:
        with pytest.raises(TreeFailed, match="Couldn't list the snapshots"):
            await GitCoderTree(str(repo)).leftovers()
    finally:
        orbit.chmod(0o755)


async def test_a_snapshot_cancelled_while_being_added_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    real = run_git
    adding = asyncio.Event()

    async def blocking(cwd: Path | str, *args: str) -> GitResult:
        if args[:2] == ("worktree", "add"):
            adding.set()
            await asyncio.Event().wait()
        return await real(cwd, *args)

    monkeypatch.setattr(git_tree, "git", blocking)
    tree = GitCoderTree(str(repo))
    task = asyncio.create_task(tree.snapshot("HEAD"))
    await adding.wait()
    assert len(snapshot_dirs(repo)) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert snapshot_dirs(repo) == [] and await tree.leftovers() == []


async def test_a_snapshot_cancelled_while_making_its_directory_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    making, release, made = held_mkdtemp(monkeypatch)
    tree = GitCoderTree(str(repo))
    task = asyncio.create_task(tree.snapshot("HEAD"))
    await asyncio.to_thread(making.wait)
    task.cancel()
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.to_thread(made.wait)
    assert snapshot_dirs(repo) == [] and await tree.leftovers() == []


async def test_a_snapshot_cancelled_twice_while_making_its_directory_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    making, release, made = held_mkdtemp(monkeypatch)
    tree = GitCoderTree(str(repo))
    task = asyncio.create_task(tree.snapshot("HEAD"))
    await asyncio.to_thread(making.wait)
    for _ in range(2):  # Again while it waits for the thread: it still removes the directory.
        task.cancel()
        await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.to_thread(made.wait)
    assert snapshot_dirs(repo) == [] and await tree.leftovers() == []


@pytest.mark.parametrize("worktree", [True, False])
async def test_a_leftover_from_the_old_naming_doesnt_block_a_snapshot(
    repo: Path, worktree: bool
) -> None:
    old = repo / ".git" / "orbit" / "review-HEAD-1"
    if worktree:
        git(repo, "worktree", "add", "-q", "--detach", str(old), "HEAD")
    else:
        old.mkdir(parents=True)
    tree = GitCoderTree(str(repo))
    snapshot = Path(await tree.snapshot("HEAD"))
    assert snapshot != old and (snapshot / "a.txt").exists()


async def test_two_sessions_can_snapshot_one_commit_at_once(repo: Path) -> None:
    first, second = GitCoderTree(str(repo)), GitCoderTree(str(repo))
    paths = await asyncio.gather(first.snapshot("HEAD"), second.snapshot("HEAD"))
    assert paths[0] != paths[1]
    assert all((Path(path) / "a.txt").exists() for path in paths)


class HeldAdd:
    """Git, but for the first ``git worktree add``, held until :meth:`release`; records the
    ``git worktree`` commands run, each as it starts."""

    def __init__(self) -> None:
        self.started: list[tuple[str, ...]] = []
        self.holding = asyncio.Event()
        self._gate = asyncio.Event()

    async def git(self, cwd: Path | str, *args: str) -> GitResult:
        """Run ``git args`` in ``cwd``, holding it first if it's the first add."""
        if args[:1] == ("worktree",):
            self.started.append(args)
        if args[:2] == ("worktree", "add") and not self.holding.is_set():
            self.holding.set()
            async with asyncio.timeout(5):
                await self._gate.wait()
        return await run_git(cwd, *args)

    def release(self) -> None:
        """Let the held add go on."""
        self._gate.set()

    def count(self, command: str) -> int:
        """How many ``git worktree command`` commands have started."""
        return sum(args[1] == command for args in self.started)


def held_add(monkeypatch: pytest.MonkeyPatch) -> HeldAdd:
    """Git for the trees, with the first ``git worktree add`` held."""
    held = HeldAdd()
    monkeypatch.setattr(git_tree, "git", held.git)
    return held


async def test_a_second_tree_s_snapshot_waits_for_one_held_mid_add(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    held = held_add(monkeypatch)
    first, second = GitCoderTree(str(repo)), GitCoderTree(str(repo))
    taking = asyncio.ensure_future(first.snapshot("HEAD"))
    await eventually(held.holding.is_set)
    waiting = asyncio.ensure_future(second.snapshot("HEAD"))
    await eventually(lambda: len(snapshot_dirs(repo)) == 2)  # Nothing to await till the lock.
    await quiet_within(0.5)
    assert held.count("add") == 1 and not waiting.done()

    held.release()
    async with asyncio.timeout(10):
        paths = await asyncio.gather(taking, waiting)
    assert held.count("add") == 2
    assert all((Path(path) / "a.txt").exists() for path in paths)


async def test_a_drop_waits_for_an_add_held_on_the_same_repository(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    dropper, taker = GitCoderTree(str(repo)), GitCoderTree(str(repo))
    dropped = await dropper.snapshot("HEAD")
    held = held_add(monkeypatch)
    taking = asyncio.ensure_future(taker.snapshot("HEAD"))
    await eventually(held.holding.is_set)
    dropping = asyncio.ensure_future(dropper.drop(dropped))
    await quiet_within(0.5)
    assert held.count("remove") == 0 and not dropping.done()

    held.release()
    async with asyncio.timeout(10):
        await asyncio.gather(taking, dropping)
    assert not Path(dropped).exists()
    assert dropped not in git(repo, "worktree", "list", "--porcelain")


async def test_a_clone_loss_worktree_list_waits_for_an_add_held_on_the_same_repository(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    held = held_add(monkeypatch)
    taking = asyncio.ensure_future(GitCoderTree(str(repo)).snapshot("HEAD"))
    await eventually(held.holding.is_set)
    checking = asyncio.ensure_future(clone_loss(repo))
    await quiet_within(0.5)
    assert held.count("list") == 0 and not checking.done()

    held.release()
    async with asyncio.timeout(10):
        await asyncio.gather(taking, checking)
    assert held.count("list") == 1


async def test_trees_of_different_repositories_dont_wait_on_each_other(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    other = init_repo(tmp_path / "other")
    commit_file(other, "b.txt", "two\n", "start")
    held = held_add(monkeypatch)
    taking = asyncio.ensure_future(GitCoderTree(str(repo)).snapshot("HEAD"))
    await eventually(held.holding.is_set)

    async with asyncio.timeout(10):
        path = await GitCoderTree(str(other)).snapshot("HEAD")
    assert (Path(path) / "b.txt").exists() and not taking.done()

    held.release()
    async with asyncio.timeout(10):
        await taking


async def test_snapshots_left_by_an_earlier_run_dont_block_a_later_one(repo: Path) -> None:
    earlier = GitCoderTree(str(repo))
    await earlier.prepare(keep=False)
    commit = await earlier.head()
    left = {await earlier.snapshot(commit), await earlier.snapshot("HEAD")}  # Never dropped.

    later = GitCoderTree(str(repo))
    taken = [await later.snapshot(commit), await later.snapshot("HEAD")]
    assert len(set(taken)) == 2 and not left & set(taken)
    for path in taken:
        await later.drop(path)
        assert not Path(path).exists()
    assert all(Path(path).exists() for path in left)


async def test_leftovers_report_snapshots_left_by_other_sessions_only(repo: Path) -> None:
    earlier, tree = GitCoderTree(str(repo)), GitCoderTree(str(repo))
    await earlier.snapshot("HEAD")
    await earlier.snapshot("HEAD")
    own = await tree.snapshot("HEAD")

    assert await tree.leftovers() == [
        "2 snapshot worktrees left in .git/orbit by earlier runs; "
        "remove them with git worktree remove."
    ]
    assert await earlier.leftovers() == [
        "1 snapshot worktree left in .git/orbit by earlier runs; "
        "remove them with git worktree remove."
    ]
    await tree.drop(own)
    assert await earlier.leftovers() == []  # Dropped, so no longer there.


async def test_leftovers_report_snapshots_of_the_old_naming(repo: Path) -> None:
    git(repo, "worktree", "add", "-q", "--detach", str(repo / ".git" / "orbit" / "review-HEAD-1"))
    notes = await GitCoderTree(str(repo)).leftovers()
    assert notes == [
        "1 snapshot worktree left in .git/orbit by earlier runs; "
        "remove them with git worktree remove."
    ]


async def test_the_coder_tree_is_not_a_leftover_snapshot(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    assert await GitCoderTree(str(repo)).leftovers() == []


async def test_untracked_lists_new_files_with_new_directories_collapsed(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    assert await tree.untracked() == frozenset()
    (path / "__pycache__").mkdir()
    (path / "__pycache__" / "x.pyc").write_text("")
    (path / ".coverage").write_text("")
    assert await tree.untracked() == frozenset({"__pycache__/", ".coverage"})


async def test_ignored_paths_are_no_longer_committed_stashed_or_listed(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = Path(await tree.prepare(keep=False))
    (path / "__pycache__").mkdir()
    (path / "__pycache__" / "x.pyc").write_text("")
    await tree.ignore({"__pycache__/"})
    await tree.ignore({"__pycache__/"})  # Ignoring again doesn't repeat it.

    assert await tree.untracked() == frozenset()
    assert not await tree.commit("nothing to commit")
    exclude = (repo / ".git" / "info" / "exclude").read_text()
    assert exclude.count("__pycache__/") == 1
    assert "orbit" in exclude


async def test_ignoring_paths_keeps_the_exclude_files_mode(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    exclude = repo / ".git" / "info" / "exclude"
    exclude.chmod(0o664)
    await tree.ignore({"__pycache__/"})
    assert "__pycache__/" in exclude.read_text()
    assert exclude.stat().st_mode & 0o777 == 0o664


async def test_ignoring_paths_that_cant_replace_the_exclude_file_leaves_it_whole(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_text("*.log\n")

    def full(source: Path, target: Path) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(TreeFailed, match="No space left on device"):
        await tree.ignore({"__pycache__/"})
    assert exclude.read_text() == "*.log\n"
    assert [p.name for p in exclude.parent.iterdir()] == ["exclude"]


async def test_ignoring_paths_that_fail_midway_leaves_the_exclude_file_whole(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_text("*.log\n")

    def full(descriptor: int) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(TreeFailed, match="No space left on device"):
        await tree.ignore({"__pycache__/"})
    assert exclude.read_text() == "*.log\n"
    assert [p.name for p in exclude.parent.iterdir()] == ["exclude"]


async def test_ignoring_paths_that_cant_be_written_raises_a_tree_failure(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    info = repo / ".git" / "info"
    (info / "exclude").unlink()
    info.rmdir()
    info.write_text("")  # Not a directory any more.
    with pytest.raises(TreeFailed, match="Couldn't ignore files in"):
        await tree.ignore({"__pycache__/"})


async def test_ignoring_paths_with_a_non_utf8_exclude_file_raises_a_tree_failure(
    repo: Path,
) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_bytes(b"# \xff\n")
    with pytest.raises(TreeFailed, match=r"Couldn't ignore files in .*exclude"):
        await tree.ignore({"__pycache__/"})


async def test_a_setup_stamp_that_cant_be_read_raises_a_tree_failure(repo: Path) -> None:
    path = Path(await GitCoderTree(str(repo)).prepare(keep=False))
    (path.parent / "coder.synced").mkdir()  # A directory in the stamp's place.
    setup, runs = counting_setup(repo)
    with pytest.raises(TreeFailed, match=r"Couldn't read the setup record in .*coder\.synced"):
        await GitCoderTree(str(repo), setup=setup).prepare(keep=False)
    assert not runs.exists()


async def test_a_setup_stamp_that_vanishes_while_read_runs_the_setup(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Path(await GitCoderTree(str(repo)).prepare(keep=False))
    stamp = path.parent / "coder.synced"
    stamp.write_text("stale")
    real_read = Path.read_text

    def read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == stamp:
            self.unlink(missing_ok=True)  # Gone after any check that it was there.
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    setup, runs = counting_setup(repo)
    await GitCoderTree(str(repo), setup=setup).prepare(keep=False)
    assert runs.read_text() == "x"


async def test_a_non_utf8_setup_stamp_raises_a_tree_failure(repo: Path) -> None:
    path = Path(await GitCoderTree(str(repo)).prepare(keep=False))
    (path.parent / "coder.synced").write_bytes(b"\xff")
    setup, _ = counting_setup(repo)
    with pytest.raises(TreeFailed, match=r"Couldn't read the setup record in .*coder\.synced"):
        await GitCoderTree(str(repo), setup=setup).prepare(keep=False)


async def test_a_watched_file_that_cant_be_read_raises_a_tree_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit_file(repo, "uv.lock", "v1\n", "lock")
    setup, runs = counting_setup(repo, watch=("uv.lock",))

    def read_bytes(self: Path) -> bytes:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(TreeFailed, match=r"Couldn't read .*uv\.lock to check the setup: denied"):
        await GitCoderTree(str(repo), setup=setup).prepare(keep=False)
    assert not runs.exists()


async def test_a_setup_that_cant_be_recorded_raises_a_tree_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup, _ = counting_setup(repo)
    real_write = whole_files.write_whole

    def write_whole(path: Path, text: str) -> None:
        if path.name == "coder.synced":
            raise PermissionError("denied")
        real_write(path, text)

    monkeypatch.setattr(git_tree, "write_whole", write_whole)
    with pytest.raises(TreeFailed, match=r"Couldn't record the setup in .*coder\.synced: denied"):
        await GitCoderTree(str(repo), setup=setup).prepare(keep=False)


async def test_a_setup_swapped_in_runs_at_the_next_prepare(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    setup, runs = counting_setup(repo)
    tree.use_setup(setup)
    await tree.prepare(keep=False)
    assert runs.read_text() == "x"
    tree.use_setup(None)
    await tree.prepare(keep=False)
    assert runs.read_text() == "x"


async def test_a_missing_root_isnt_in_a_repository(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(TreeFailed, match=f"{missing} isn't in a git repository"):
        await GitCoderTree(str(missing)).head()


async def test_the_repositorys_git_directory_is_found_once(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    found: list[str] = []
    real = find_git_common_dir

    async def counting(path: str) -> str | None:
        found.append(path)
        return await real(path)

    monkeypatch.setattr(git_tree, "find_git_common_dir", counting)
    tree = GitCoderTree(str(repo))
    await tree.prepare(keep=False)
    await tree.head()
    await tree.leftovers()
    assert found == [str(repo)]


async def test_a_setup_that_cant_start_raises_a_tree_failure(repo: Path) -> None:
    tree = GitCoderTree(str(repo), Setup(command=("orbit-no-such-command", "--sync")))
    with pytest.raises(TreeFailed, match=r"^Could not start 'orbit-no-such-command': no such pro"):
        await tree.prepare(keep=False)


async def test_dropping_a_tree_git_never_registered_says_git_worktree_failed(
    repo: Path, tmp_path: Path
) -> None:
    stray = tmp_path / "stray"
    stray.mkdir()
    with pytest.raises(TreeFailed, match=r"^git worktree failed: .*is not a working tree"):
        await GitCoderTree(str(repo)).drop(str(stray))


async def test_reading_worktree_lines_outside_a_repository_says_why_unlocked(
    tmp_path: Path,
) -> None:
    async with asyncio.timeout(10):
        with pytest.raises(TreeFailed, match=r"^git worktree failed: .*not a git repository"):
            await git_tree.read_worktree_lines(tmp_path, None, "list", "--porcelain")


async def test_reading_worktree_lines_gives_the_non_blank_lines(repo: Path) -> None:
    common = await find_git_common_dir(str(repo))
    assert common is not None
    lines = await git_tree.read_worktree_lines(repo, Path(common), "list", "--porcelain")
    assert lines[0] == f"worktree {repo}" and all(line.strip() for line in lines)
