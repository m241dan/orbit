import asyncio
import re
import sys
import tempfile
import threading
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.ports import RunSetup, SetupRunners, TreeFailed
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.commits import Commit, commit_message, has_commit_of_any
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.agent.external import git_tree
from orbit.agent.external.clone_loss import clone_loss
from orbit.agent.external.git import GitResult, GitUnavailable
from orbit.agent.external.git import git as run_git
from orbit.agent.external.git_tree import (
    GitCoderTree,
    Landing,
    advance_branch,
    catch_up,
    commit_all,
    is_dirty,
    land_commit,
    list_untracked,
    read_tip,
    rebase_onto,
    run_setup_beside_orbit,
    set_up_tree,
)
from orbit.agent.external.repository import find_git_common_dir
from orbit.agent.external.worktree_locks import find_worktree_lock
from orbit.protocol import TaskSpec
from tests.git_repo import commit_file, git, init_repo
from tests.os_errors import DENIED, deny
from tests.waiting import eventually, take_turns


def log(cwd: Path, ref: str = "HEAD") -> list[str]:
    return git(cwd, "log", "--format=%s", ref).splitlines()


def coder_worktree(repo: Path) -> Path:
    path = repo / ".git" / "orbit" / "coder"
    git(repo, "worktree", "add", "-q", "-b", "orbit/coder", str(path), "HEAD")
    return path


def main_tip(repo: Path) -> str:
    return git(repo, "rev-parse", "main")


async def test_commit_records_the_work_or_reports_there_was_none(repo: Path) -> None:
    path = coder_worktree(repo)
    assert not await commit_all(path, "nothing")

    (path / "b.txt").write_text("two\n")
    assert await commit_all(path, "Add b\n\nadded the b file")
    assert log(path)[0] == "Add b"
    assert git(path, "status", "--porcelain") == ""


async def test_a_commit_keeps_heading_lines_whatever_commit_cleanup_says(repo: Path) -> None:
    git(repo, "config", "commit.cleanup", "strip")
    task = TaskSpec(prompt="Add b\n\n# Where\n\nIn b.txt.")
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    assert await commit_all(path, commit_message(task, ["Add b"]))

    messages = await GitCoderTree(str(repo)).messages([git(path, "rev-parse", "HEAD")])
    assert has_commit_of_any(messages, ((task, None),))


def test_an_initialised_repository_has_an_empty_hooks_directory(tmp_path: Path) -> None:
    hooks = init_repo(tmp_path / "repo") / ".git" / "hooks"

    assert hooks.is_dir()
    assert list(hooks.iterdir()) == []


def test_a_repository_fixture_has_an_empty_hooks_directory(repo: Path) -> None:
    hooks = repo / ".git" / "hooks"

    assert hooks.is_dir()
    assert list(hooks.iterdir()) == []


async def test_a_failing_commit_raises_with_gits_message(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'hook says no' >&2\nexit 1\n")
    hook.chmod(0o755)
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    with pytest.raises(TreeFailed, match="hook says no"):
        await commit_all(path, "Add b")


async def test_commit_raises_when_git_cant_tell_whats_staged(repo: Path) -> None:
    path = coder_worktree(repo)
    commit_file(path, "b.txt", "two\n", "Add b")
    before = git(path, "rev-parse", "HEAD")
    tree_id = git(path, "rev-parse", "HEAD^{tree}")
    (repo / ".git" / "objects" / tree_id[:2] / tree_id[2:]).unlink()
    (path / "c.txt").write_text("three\n")

    with pytest.raises(TreeFailed, match=r"git diff failed: .*bad tree object"):
        await commit_all(path, "Add c")
    assert git(path, "rev-parse", "HEAD") == before


async def test_a_rebase_failing_without_conflicts_raises_with_gits_message(repo: Path) -> None:
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b")
    commit_file(repo, "c.txt", "three\n", "user's commit")
    (path / "c.txt").write_text("in the way\n")

    with pytest.raises(TreeFailed, match=r"(?s)git rebase failed: .*c\.txt") as raised:
        await rebase_onto(path, main_tip(repo), "main")
    assert "no rebase in progress" not in str(raised.value)
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert log(path)[0] == "Add b"
    assert (path / "c.txt").read_text() == "in the way\n"


async def test_a_rebase_refused_before_it_starts_raises_with_gits_message(repo: Path) -> None:
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "c.txt", "three\n", "user's commit")
    hook = repo / ".git" / "hooks" / "pre-rebase"
    hook.write_text("#!/bin/sh\necho refused by the hook\nexit 1\n")
    hook.chmod(0o755)

    refused = r"(?s)git rebase failed: .*refused by the hook"
    with pytest.raises(TreeFailed, match=refused) as raised:
        await rebase_onto(path, main_tip(repo), "main")
    assert "no rebase in progress" not in str(raised.value).lower()
    assert git(path, "rev-parse", "HEAD") == before
    assert git(path, "branch", "--show-current") == "orbit/coder"


async def test_a_rebase_is_aborted_even_when_listing_its_conflicts_fails(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    path = coder_worktree(repo)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    real = run_git

    async def failing_diff(cwd: Path | str, *args: str) -> GitResult:
        if args[0] == "diff":
            return GitResult(128, b"", b"fatal: out of memory")
        return await real(cwd, *args)

    monkeypatch.setattr(git_tree, "git", failing_diff)
    with pytest.raises(TreeFailed, match="out of memory"):
        await rebase_onto(path, main_tip(repo), "main")
    assert not (repo / ".git" / "worktrees" / "coder" / "rebase-merge").exists()
    assert git(path, "rev-parse", "HEAD") == before
    assert git(path, "branch", "--show-current") == "orbit/coder"


async def test_a_rebase_cancelled_while_running_is_aborted(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    path = coder_worktree(repo)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    real = run_git
    rebasing = asyncio.Event()

    async def hanging_rebase(cwd: Path | str, *args: str) -> GitResult:
        result = await real(cwd, *args)
        if args[0] == "rebase" and "--abort" not in args:
            rebasing.set()
            await asyncio.Event().wait()
        return result

    monkeypatch.setattr(git_tree, "git", hanging_rebase)
    task = asyncio.create_task(rebase_onto(path, main_tip(repo), "main"))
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
    path = coder_worktree(repo)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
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
    task = asyncio.create_task(rebase_onto(path, main_tip(repo), "main"))
    await listing.wait()
    task.cancel()
    await aborting.wait()
    task.cancel()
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
    path = coder_worktree(repo)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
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
    task = asyncio.create_task(rebase_onto(path, main_tip(repo), "main"))
    await rebasing.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_a_failing_abort_doesnt_hide_why_the_rebase_failed(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    path = coder_worktree(repo)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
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
        await rebase_onto(path, main_tip(repo), "main")


async def test_a_git_failure_reading_the_checked_out_branch_fails_the_merge_and_moves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b")
    base, coder = main_tip(repo), git(path, "rev-parse", "HEAD")
    ran = failing_git(monkeypatch, "symbolic-ref")
    with pytest.raises(TreeFailed, match="git symbolic-ref failed: fatal: bad object deadbeef"):
        await advance_branch(repo, "main", base, coder, "orbit/coder")
    assert not [args for args in ran if args[0] in ("merge", "update-ref")]
    assert log(repo, "main")[0] == "start"
    assert git(repo, "status", "--porcelain") == ""


async def test_a_git_failure_reading_the_checked_out_branch_fails_fixing_the_base(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    failing_git(monkeypatch, "symbolic-ref")
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git symbolic-ref failed: fatal: bad object deadbeef"):
        await tree.fix_base()


async def test_symbolic_ref_exiting_1_still_means_a_detached_checkout(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    failing_git(monkeypatch, "symbolic-ref", status=1)
    path = coder_worktree(repo)
    assert await GitCoderTree(str(repo)).fix_base() is None
    merge = await land_commit(repo, None, Landing(path, "refs/heads/orbit/coder", "HEAD"))
    assert merge.result == "detached"
    assert merge.detail == (
        "There's no branch to merge into (detached HEAD); the work is on orbit/coder."
    )


async def test_a_git_failure_checking_for_the_coder_branch_fails_leftovers(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    coder_worktree(repo)
    failing_git(monkeypatch, "rev-parse", "--verify")
    with pytest.raises(TreeFailed, match="git rev-parse failed: fatal: bad object deadbeef"):
        await tree.leftovers()


async def test_rev_parse_verify_exiting_1_still_means_a_missing_coder_branch(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b")
    assert await tree.leftovers()
    failing_git(monkeypatch, "rev-parse", "--verify", status=1)
    assert await tree.leftovers() == []


async def test_catching_up_leaves_unmerged_work_that_conflicts_with_the_base(repo: Path) -> None:
    path = coder_worktree(repo)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    await catch_up(path, main_tip(repo), "main")
    assert log(path)[:2] == ["Orbit edits a", "start"]
    assert git(path, "status", "--porcelain") == ""


def failing_git(
    monkeypatch: pytest.MonkeyPatch, *command: str, status: int = 128
) -> list[tuple[str, ...]]:
    ran: list[tuple[str, ...]] = []

    async def fake(cwd: Path | str, *args: str) -> GitResult:
        ran.append(args)
        if args[: len(command)] == command:
            return GitResult(status, b"", b"fatal: bad object deadbeef\n")
        return await run_git(cwd, *args)

    monkeypatch.setattr(git_tree, "git", fake)
    return ran


def failing_merge_base(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    return failing_git(monkeypatch, "merge-base")


async def test_landing_raises_when_git_cant_tell_an_ancestor_and_moves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b")
    landing = Landing(path, "refs/heads/orbit/coder", git(path, "rev-parse", "HEAD"))
    ran = failing_merge_base(monkeypatch)
    with pytest.raises(TreeFailed, match="git merge-base failed: fatal: bad object deadbeef"):
        await land_commit(repo, "main", landing)
    assert not [args for args in ran if args[0] in ("rebase", "merge", "update-ref")]


async def test_catching_up_raises_when_git_cant_tell_an_ancestor_and_moves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    path = coder_worktree(repo)
    commit_file(repo, "c.txt", "three\n", "user's commit")
    ran = failing_merge_base(monkeypatch)
    with pytest.raises(TreeFailed, match="git merge-base failed: fatal: bad object deadbeef"):
        await catch_up(path, main_tip(repo), "main")
    assert not [args for args in ran if args[0] in ("rebase", "merge")]


def warning_git(monkeypatch: pytest.MonkeyPatch) -> None:

    async def fake(cwd: Path | str, *args: str) -> GitResult:
        result = await run_git(cwd, *args)
        return GitResult(result.status, result.output, b"warning: noise\n" + result.errors)

    monkeypatch.setattr(git_tree, "git", fake)


async def test_a_git_warning_doesnt_change_what_the_tree_reads(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    tree = GitCoderTree(str(repo))
    path = coder_worktree(repo)
    warning_git(monkeypatch)
    assert not await is_dirty(path)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
    assert await read_tip(repo, "orbit/coder") == git(path, "rev-parse", "HEAD")
    assert await list_untracked(path) == frozenset()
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
    path = coder_worktree(repo)
    (path / "a.txt").write_text("orbit\n")
    await commit_all(path, "Orbit edits a")
    git(repo, "tag", "orbit/coder", "main")
    assert await tree.leftovers() == ["1 commit on orbit/coder not yet merged into main."]


def counting_setup(repo: Path, watch: tuple[str, ...] = ()) -> tuple[Setup, Path]:
    runs = repo.parent / "setup-runs"
    command = (sys.executable, "-c", f"open({str(runs)!r}, 'a').write('x')")
    return Setup(command=command, watch=watch), runs


async def set_up(
    setup: Setup | None,
    path: Path,
    stamps: list[str],
    run: RunSetup | SetupRunners = run_setup_beside_orbit,
) -> None:
    await set_up_tree(setup, path, lambda: stamps[-1] if stamps else None, stamps.append, run)


def marking(marks: list[str | None]) -> SetupRunners:
    async def mark(path: str) -> str | None:
        return marks.pop(0)

    return SetupRunners(run_setup_beside_orbit, run_setup_beside_orbit, mark)


async def test_setup_reruns_only_when_a_watched_file_changes(repo: Path) -> None:
    (repo / "uv.lock").write_text("v1\n")
    setup, runs = counting_setup(repo, watch=("uv.lock",))
    stamps: list[str] = []

    await set_up(setup, repo, stamps)
    await set_up(setup, repo, stamps)
    assert runs.read_text() == "x"

    (repo / "a.txt").write_text("two\n")
    await set_up(setup, repo, stamps)
    assert runs.read_text() == "x"

    (repo / "uv.lock").write_text("v2\n")
    await set_up(setup, repo, stamps)
    assert runs.read_text() == "xx"


async def test_setup_reruns_when_the_image_it_runs_on_is_marked_differently(repo: Path) -> None:
    setup, runs = counting_setup(repo)
    stamps: list[str] = []
    runners = marking([None, None, "sha256:slice-protoc", "sha256:slice-protoc", None])

    for _ in range(5):
        await set_up(setup, repo, stamps, runners)

    assert runs.read_text() == "xxx"


async def test_any_of_several_watched_files_changing_reruns_setup(repo: Path) -> None:
    (repo / "uv.lock").write_text("v1\n")
    setup, runs = counting_setup(repo, watch=("uv.lock", "deps/extra.txt"))
    stamps: list[str] = []
    await set_up(setup, repo, stamps)
    assert runs.read_text() == "x"

    (repo / "deps").mkdir()
    (repo / "deps" / "extra.txt").write_text("pin\n")
    await set_up(setup, repo, stamps)
    assert runs.read_text() == "xx"


async def test_setup_without_watched_files_runs_once(repo: Path) -> None:
    setup, runs = counting_setup(repo)
    stamps: list[str] = []
    await set_up(setup, repo, stamps)
    (repo / "uv.lock").write_text("v1\n")
    await set_up(setup, repo, stamps)
    assert runs.read_text() == "x"


async def test_a_changed_setup_command_runs_again(repo: Path) -> None:
    setup, runs = counting_setup(repo)
    stamps: list[str] = []
    await set_up(setup, repo, stamps)
    other = Setup(command=(*setup.command, "again"))
    await set_up(other, repo, stamps)
    assert runs.read_text() == "xx"


async def test_a_failing_setup_raises_and_runs_again_next_time(repo: Path) -> None:
    command = (sys.executable, "-c", "import sys; print('no network'); sys.exit(1)")
    stamps: list[str] = []
    for _ in range(2):
        with pytest.raises(TreeFailed, match="no network"):
            await set_up(Setup(command=command), repo, stamps)
    assert stamps == []


async def test_setup_checks_its_files_off_the_event_loops_thread(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "uv.lock").write_text("v1\n")
    setup, runs = counting_setup(repo, watch=("uv.lock",))
    threads: list[threading.Thread] = []
    stamps: list[str] = []
    real_read_bytes = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        if self.name == "uv.lock":
            threads.append(threading.current_thread())
        return real_read_bytes(self)

    def read_stamp() -> str | None:
        threads.append(threading.current_thread())
        return stamps[-1] if stamps else None

    def write_stamp(digest: str) -> None:
        threads.append(threading.current_thread())
        stamps.append(digest)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    for _ in range(2):
        await set_up_tree(setup, repo, read_stamp, write_stamp, run_setup_beside_orbit)

    assert runs.read_text() == "x"
    assert len(threads) == 5
    assert threading.current_thread() not in threads


async def test_without_setup_nothing_is_run_or_recorded(repo: Path) -> None:
    (repo / "uv.lock").write_text("v1\n")
    stamps: list[str] = []
    await set_up(None, repo, stamps)
    assert stamps == []


async def test_base_commit_is_the_checkouts_head_before_the_tree_is_prepared(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    assert await tree.base_commit() == git(repo, "rev-parse", "HEAD")
    assert not (repo / ".git" / "orbit" / "coder").exists()


async def test_base_commit_follows_the_base_branch(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = coder_worktree(repo)
    commit_file(repo, "c.txt", "three\n", "user's commit")
    assert await tree.base_commit() == git(repo, "rev-parse", "main")
    assert await tree.base_commit() != git(path, "rev-parse", "HEAD")


async def test_a_commits_time_is_when_git_says_it_was_committed(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    commit = git(repo, "rev-parse", "HEAD")
    seconds = int(git(repo, "show", "--no-patch", "--format=%ct", commit))
    committed_at = datetime.fromtimestamp(seconds, UTC)
    assert await tree.find_commit_time(commit) == committed_at
    assert await tree.find_commit_time(commit[:7]) == committed_at


async def test_a_commit_git_doesnt_know_has_no_time(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    assert await tree.find_commit_time("fedcba9876543210") is None


async def test_base_commit_on_a_detached_checkout_is_its_head(repo: Path) -> None:
    git(repo, "checkout", "-q", "--detach")
    tree = GitCoderTree(str(repo))
    assert await tree.fix_base() is None
    assert await tree.base_commit() == git(repo, "rev-parse", "HEAD")


async def test_show_gives_each_commits_message_and_diff(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b")
    first = git(path, "rev-parse", "HEAD")
    (path / "c.txt").write_text("three\n")
    await commit_all(path, "Add c")
    shown = await tree.show([first, git(path, "rev-parse", "HEAD")])
    assert shown.index("Add b") < shown.index("+two") < shown.index("Add c") < shown.index("+three")


async def test_messages_gives_each_commits_whole_message_in_the_order_asked(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b\n\nPlan: docs/x.md\n\nAdd it.")
    first = git(path, "rev-parse", "HEAD")
    (path / "c.txt").write_text("three\n")
    await commit_all(path, "Add c")
    messages = await tree.messages([git(path, "rev-parse", "HEAD"), first])
    assert messages == ["Add c", "Add b\n\nPlan: docs/x.md\n\nAdd it."]


async def test_messages_of_no_commits_is_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    assert await tree.messages([]) == []


async def test_messages_of_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git show failed"):
        await tree.messages(["0" * 40])


async def test_landed_since_gives_the_subjects_on_the_base_after_a_commit_oldest_first(
    repo: Path,
) -> None:
    tree = GitCoderTree(str(repo))
    await tree.fix_base()
    reviewed = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add B")
    commit_file(repo, "c.txt", "three\n", "Add C")
    assert await tree.landed_since(reviewed) == ["Add B", "Add C"]


async def test_landed_since_the_base_commit_is_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    assert await tree.landed_since(await tree.base_commit()) == []


async def test_landed_since_leaves_out_commits_not_on_the_base(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = coder_worktree(repo)
    reviewed = git(repo, "rev-parse", "HEAD")
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Unmerged work")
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


async def test_listing_under_folders_lists_only_what_they_hold(repo: Path) -> None:
    for folder in ("spec/lint", "orbit-spec", "specs", "src/spec", "[s]pec"):
        (repo / folder).mkdir(parents=True)
        commit_file(repo, f"{folder}/a.py", "x\n", f"Add {folder}")
    tree = GitCoderTree(str(repo / "src"))

    listed = await tree.list_tracked_under("HEAD", ("spec", "orbit-spec", "s*"))

    assert sorted(listed) == ["orbit-spec/a.py", "spec/lint/a.py"]


async def test_listing_under_no_folder_that_is_a_path_inside_the_tree_lists_nothing(
    repo: Path,
) -> None:
    commit_file(repo, "b.txt", "two\n", "Add B")
    tree = GitCoderTree(str(repo))

    assert await tree.list_tracked_under("HEAD", ("", "..", "/etc")) == []


async def test_reading_under_a_folder_gives_bytes_with_executables_and_symlinks(
    repo: Path,
) -> None:
    (repo / "spec").mkdir()
    (repo / "spec" / "image.png").write_bytes(b"\x89PNG\xff\xfe")
    (repo / "spec" / "run.sh").write_text("echo ran\n")
    (repo / "spec" / "run.sh").chmod(0o755)
    (repo / "spec" / "linked").symlink_to("image.png")
    git(repo, "add", "spec")
    git(repo, "commit", "-q", "-m", "Add the spec folder")
    tree = GitCoderTree(str(repo))

    read = await tree.read_tracked_under("HEAD", "spec")

    assert read == [
        TrackedFile("spec/image.png", "file", b"\x89PNG\xff\xfe"),
        TrackedFile("spec/linked", "symlink", b"image.png"),
        TrackedFile("spec/run.sh", "executable", b"echo ran\n"),
    ]


async def test_reading_under_a_folder_leaves_out_a_submodule(repo: Path) -> None:
    (repo / "spec").mkdir()
    commit_file(repo, "spec/orbit.toml", "[lint]\n", "Add the spec folder")
    commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{commit},spec/vendored")
    git(repo, "commit", "-q", "-m", "Add a submodule")
    tree = GitCoderTree(str(repo))

    read = await tree.read_tracked_under("HEAD", "spec")

    assert read == [TrackedFile("spec/orbit.toml", "file", b"[lint]\n")]


async def test_reading_tracked_paths_gives_bytes_with_their_kinds_leaving_out_the_rest(
    repo: Path,
) -> None:
    (repo / "spec").mkdir()
    (repo / "spec" / "orbit.toml").write_bytes(b"\xff\xfe")
    (repo / "spec" / "linked").symlink_to("orbit.toml")
    (repo / "spec" / "other.txt").write_text("other\n")
    git(repo, "add", "spec")
    git(repo, "commit", "-q", "-m", "Add the spec folder")
    commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{commit},spec/vendored")
    git(repo, "commit", "-q", "-m", "Add a submodule")
    tree = GitCoderTree(str(repo))

    read = await tree.read_tracked(
        "HEAD", ["spec/orbit.toml", "spec/linked", "spec/vendored", "spec/missing", "../x"]
    )

    assert read == [
        TrackedFile("spec/linked", "symlink", b"orbit.toml"),
        TrackedFile("spec/orbit.toml", "file", b"\xff\xfe"),
    ]


async def test_reading_tracked_paths_at_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await tree.read_tracked("0" * 40, ["spec/orbit.toml"])


async def test_reading_under_a_folder_at_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await tree.read_tracked_under("0" * 40, "spec")


async def test_read_blobs_leaves_out_a_submodule(repo: Path) -> None:
    (repo / "spec").mkdir()
    commit_file(repo, "spec/orbit.toml", "[lint]\n", "Add the spec folder")
    commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{commit},spec/vendored")
    git(repo, "commit", "-q", "-m", "Add a submodule")
    tree = GitCoderTree(str(repo))

    read = await tree.read_blobs("HEAD", ["spec/orbit.toml", "spec/vendored"])

    assert read == {"spec/orbit.toml": "[lint]"}


async def test_read_blobs_reads_a_name_holding_a_line_break(repo: Path) -> None:
    (repo / "spec").mkdir()
    commit_file(repo, "spec/a\nb", "broken\n", "Add a broken name")
    tree = GitCoderTree(str(repo))

    assert await tree.read_blobs("HEAD", ["spec/a\nb"]) == {"spec/a\nb": "broken"}


async def test_read_blobs_reads_of_more_paths_than_one_listing_asks(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    commit_file(repo, "z.txt", "last\n", "Add Z")
    asked = [f"missing-{n:04}.txt" for n in range(1200)]
    read = await tree.read_blobs("HEAD", ["a.txt", *asked, "z.txt"])
    assert set(read) == {"a.txt", "z.txt"}
    assert read["z.txt"] == "last"


async def test_read_blobs_at_an_unknown_commit_fails(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await tree.read_blobs("0" * 40, ["a.txt"])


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


async def test_a_copy_is_a_detached_tree_at_the_commit_until_dropped(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    path = coder_worktree(repo)
    (path / "b.txt").write_text("two\n")
    await commit_all(path, "Add b")
    commit = git(path, "rev-parse", "HEAD")
    (path / "c.txt").write_text("three\n")
    await commit_all(path, "Add c")

    copy = Path(await tree.copy(commit))
    assert copy.parent == repo / ".git" / "orbit" / "copies"
    assert (copy / "b.txt").exists() and not (copy / "c.txt").exists()
    assert git(copy, "rev-parse", "HEAD") == commit
    assert git(copy, "branch", "--show-current") == ""

    await tree.drop_copy(str(copy))
    assert not copy.exists()
    assert str(copy) not in git(repo, "worktree", "list")


async def test_a_locked_copy_is_dropped(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    copy = Path(await tree.copy("HEAD"))
    git(repo, "worktree", "lock", str(copy))

    await tree.drop_copy(str(copy))
    assert not copy.exists()
    assert str(copy) not in git(repo, "worktree", "list")
    assert await tree.copies() == []


async def test_two_copies_of_one_commit_are_separate(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    commit = git(repo, "rev-parse", "HEAD")
    first, second = await tree.copy(commit), await tree.copy(commit)
    assert first != second


async def test_a_copy_is_named_for_its_commit_not_the_ref(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    copy = Path(await tree.copy("HEAD"))
    assert copy.name.startswith(f"copy-{git(repo, 'rev-parse', 'HEAD')[:12]}-")
    await tree.drop_copy(str(copy))


async def test_a_copy_of_a_missing_commit_fails_and_leaves_nothing(repo: Path) -> None:
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match="'no-such-commit' names no commit"):
        await tree.copy("no-such-commit")
    assert await tree.copies() == []


def copy_dirs(repo: Path) -> list[Path]:
    return list((repo / ".git" / "orbit" / "copies").glob("copy-*"))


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
async def test_a_failed_copy_leaves_no_directory_or_worktree(
    monkeypatch: pytest.MonkeyPatch, repo: Path, after: bool
) -> None:
    failing_add(monkeypatch, after=after)
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"index\.lock"):
        await tree.copy("HEAD")
    assert copy_dirs(repo) == []
    assert "copy-" not in git(repo, "worktree", "list")
    assert await GitCoderTree(str(repo)).copies() == []


async def test_a_failed_copy_left_locked_is_unregistered(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    failing_add(monkeypatch, after=True, lock=True)
    tree = GitCoderTree(str(repo))
    with pytest.raises(TreeFailed, match=r"index\.lock"):
        await tree.copy("HEAD")
    assert copy_dirs(repo) == []
    assert "copy-" not in git(repo, "worktree", "list", "--porcelain")
    assert list((repo / ".git" / "worktrees").glob("copy-*")) == []
    assert await GitCoderTree(str(repo)).copies() == []


async def test_a_failing_cleanup_doesnt_hide_why_the_copy_failed(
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
        await tree.copy("HEAD")
    assert copy_dirs(repo) == [] and await tree.copies() == []


async def test_an_unremovable_copy_directory_doesnt_hide_why_the_copy_failed(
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
            await tree.copy("HEAD")
    finally:
        (repo / ".git" / "orbit" / "copies").chmod(0o755)
    left = copy_dirs(repo)
    assert len(left) == 1
    assert await tree.copies() == [str(left[0])]


async def test_a_copy_whose_directory_cant_be_made_raises(repo: Path) -> None:
    orbit = repo / ".git" / "orbit"
    orbit.mkdir()
    orbit.chmod(0o555)
    tree = GitCoderTree(str(repo))
    try:
        with pytest.raises(TreeFailed) as failed:
            await tree.copy("HEAD")
    finally:
        orbit.chmod(0o755)
    assert str(failed.value) == f"Couldn't make a copy directory in {orbit / 'copies'}: {DENIED}"
    assert copy_dirs(repo) == [] and await tree.copies() == []


async def test_snapshots_that_cant_be_listed_raise(repo: Path) -> None:
    orbit = repo / ".git" / "orbit"
    orbit.mkdir()
    orbit.chmod(0o000)
    try:
        with pytest.raises(TreeFailed) as failed:
            await GitCoderTree(str(repo)).leftovers()
    finally:
        orbit.chmod(0o755)
    assert str(failed.value) == f"Couldn't list the snapshots in {orbit}: {DENIED}"


async def test_a_copy_cancelled_while_being_added_leaves_nothing(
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
    task = asyncio.create_task(tree.copy("HEAD"))
    await adding.wait()
    assert len(copy_dirs(repo)) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert copy_dirs(repo) == [] and await tree.copies() == []


async def test_a_copy_cancelled_while_making_its_directory_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    making, release, made = held_mkdtemp(monkeypatch)
    tree = GitCoderTree(str(repo))
    task = asyncio.create_task(tree.copy("HEAD"))
    await asyncio.to_thread(making.wait)
    task.cancel()
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.to_thread(made.wait)
    assert copy_dirs(repo) == [] and await tree.copies() == []


async def test_a_copy_cancelled_twice_while_making_its_directory_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    making, release, made = held_mkdtemp(monkeypatch)
    tree = GitCoderTree(str(repo))
    task = asyncio.create_task(tree.copy("HEAD"))
    await asyncio.to_thread(making.wait)
    for _ in range(2):
        task.cancel()
        await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.to_thread(made.wait)
    assert copy_dirs(repo) == [] and await tree.copies() == []


async def test_two_sessions_can_copy_one_commit_at_once(repo: Path) -> None:
    first, second = GitCoderTree(str(repo)), GitCoderTree(str(repo))
    paths = await asyncio.gather(first.copy("HEAD"), second.copy("HEAD"))
    assert paths[0] != paths[1]
    assert all((Path(path) / "a.txt").exists() for path in paths)


class HeldAdd:
    """Git, but for the first ``git worktree add``, held until :meth:`release`; records the
    ``git worktree`` commands run, each as it starts, and counts the lookups of the worktree lock
    each takes first."""

    def __init__(self) -> None:
        self.started: list[tuple[str, ...]] = []
        self.locking = 0
        self.holding = asyncio.Event()
        self._gate = asyncio.Event()

    def find_lock(self, common_dir: Path) -> asyncio.Lock:
        self.locking += 1
        return find_worktree_lock(common_dir)

    async def git(self, cwd: Path | str, *args: str) -> GitResult:
        if args[:1] == ("worktree",):
            self.started.append(args)
        if args[:2] == ("worktree", "add") and not self.holding.is_set():
            self.holding.set()
            async with asyncio.timeout(5):
                await self._gate.wait()
        return await run_git(cwd, *args)

    def release(self) -> None:
        self._gate.set()

    def count(self, command: str) -> int:
        return sum(args[1] == command for args in self.started)


def held_add(monkeypatch: pytest.MonkeyPatch) -> HeldAdd:
    held = HeldAdd()
    monkeypatch.setattr(git_tree, "git", held.git)
    monkeypatch.setattr(git_tree, "find_worktree_lock", held.find_lock)
    return held


async def wait_for_the_lock(held: HeldAdd, lookups: int) -> None:
    await eventually(lambda: held.locking == lookups)
    await take_turns()


async def test_a_second_tree_s_copy_waits_for_one_held_mid_add(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    held = held_add(monkeypatch)
    first, second = GitCoderTree(str(repo)), GitCoderTree(str(repo))
    taking = asyncio.ensure_future(first.copy("HEAD"))
    await eventually(held.holding.is_set)
    waiting = asyncio.ensure_future(second.copy("HEAD"))
    await wait_for_the_lock(held, 2)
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
    dropped = await dropper.copy("HEAD")
    held = held_add(monkeypatch)
    taking = asyncio.ensure_future(taker.copy("HEAD"))
    await eventually(held.holding.is_set)
    dropping = asyncio.ensure_future(dropper.drop_copy(dropped))
    await wait_for_the_lock(held, 2)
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
    taking = asyncio.ensure_future(GitCoderTree(str(repo)).copy("HEAD"))
    await eventually(held.holding.is_set)
    checking = asyncio.ensure_future(clone_loss(repo))
    await wait_for_the_lock(held, 2)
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
    taking = asyncio.ensure_future(GitCoderTree(str(repo)).copy("HEAD"))
    await eventually(held.holding.is_set)

    async with asyncio.timeout(10):
        path = await GitCoderTree(str(other)).copy("HEAD")
    assert (Path(path) / "b.txt").exists() and not taking.done()

    held.release()
    async with asyncio.timeout(10):
        await taking


async def test_leftovers_report_every_snapshot_an_older_orbit_left(repo: Path) -> None:
    for name in ("snapshot-0123456789ab-one", "snapshot-0123456789ab-two"):
        git(repo, "worktree", "add", "-q", "--detach", str(repo / ".git" / "orbit" / name))
    tree = GitCoderTree(str(repo))
    await tree.drop_copy(await tree.copy("HEAD"))

    assert await tree.leftovers() == [
        "2 snapshot worktrees left in .git/orbit by earlier runs; "
        "remove them with git worktree remove."
    ]


async def test_leftovers_report_snapshots_of_the_old_naming(repo: Path) -> None:
    git(repo, "worktree", "add", "-q", "--detach", str(repo / ".git" / "orbit" / "review-HEAD-1"))
    notes = await GitCoderTree(str(repo)).leftovers()
    assert notes == [
        "1 snapshot worktree left in .git/orbit by earlier runs; "
        "remove them with git worktree remove."
    ]


async def test_an_older_orbits_coder_worktree_is_not_a_leftover_snapshot(repo: Path) -> None:
    coder_worktree(repo)
    assert await GitCoderTree(str(repo)).leftovers() == []


async def test_untracked_lists_new_files_with_new_directories_collapsed(repo: Path) -> None:
    assert await list_untracked(repo) == frozenset()
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "x.pyc").write_text("")
    (repo / ".coverage").write_text("")
    assert await list_untracked(repo) == frozenset({"__pycache__/", ".coverage"})


async def test_a_watched_file_that_cant_be_read_raises_a_tree_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "uv.lock").write_text("v1\n")
    setup, runs = counting_setup(repo, watch=("uv.lock",))

    def read_bytes(self: Path) -> bytes:
        raise deny(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(TreeFailed) as failed:
        await set_up(setup, repo, [])
    assert str(failed.value) == f"Couldn't read {repo / 'uv.lock'} to check the setup: {DENIED}"
    assert not runs.exists()


async def test_a_missing_root_isnt_in_a_repository(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(TreeFailed, match=f"{missing} isn't in a git repository"):
        await GitCoderTree(str(missing)).copies()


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
    await tree.drop_copy(await tree.copy("HEAD"))
    await tree.copies()
    await tree.leftovers()
    assert found == [str(repo)]


async def test_a_setup_that_cant_start_raises_a_tree_failure(repo: Path) -> None:
    setup = Setup(command=("orbit-no-such-command", "--sync"))
    with pytest.raises(TreeFailed, match=r"^Could not start 'orbit-no-such-command': no such pro"):
        await set_up(setup, repo, [])


async def test_dropping_a_tree_git_never_registered_says_git_worktree_failed(
    repo: Path, tmp_path: Path
) -> None:
    stray = tmp_path / "stray"
    stray.mkdir()
    with pytest.raises(TreeFailed, match=r"^git worktree failed: .*is not a working tree"):
        await GitCoderTree(str(repo)).drop_copy(str(stray))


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
