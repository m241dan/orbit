import errno
import os
import subprocess
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.ports import CoderTree, SetAside, SetupRunners, TreeFailed
from orbit.agent.domain.checks import Setup
from orbit.agent.domain.coder_tree import word_not_own_file
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.agent.external.checkout_tree import (
    CheckoutCoderTree,
    add_excludes,
    drop_ignores_in,
    ignore_in,
    read_stamp,
    write_stamp,
)
from orbit.agent.external.git_checkouts import GitCheckouts, pin_config
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import IGNORE_HEADER, GitCoderTree, mark_beside_orbit
from tests.git_repo import commit_file, git, init_repo

pytestmark = pytest.mark.usefixtures("git_identity")


def checkout_tree(repo: Path, state: Path, setup: Setup | None = None) -> CheckoutCoderTree:
    mirror = GitMirror(state, "ws1", str(repo))
    checkouts = GitCheckouts(state, lambda _: mirror)
    return CheckoutCoderTree(GitCoderTree(str(repo), setup), mirror, checkouts, "ws1")


async def refuse_setup(setup: Setup, path: str) -> str | None:
    return "no network"


def log(cwd: Path, ref: str = "HEAD") -> list[str]:
    return git(cwd, "log", "--format=%s", ref).splitlines()


def files_under(directory: Path) -> list[Path]:
    return [path for path in directory.rglob("*") if path.is_file()]


async def committed(tree: CoderTree, name: str, text: str, message: str) -> Path:
    path = Path(await tree.prepare(keep=False))
    (path / name).write_text(text)
    assert await tree.commit(message)
    return path


async def test_integrate_fast_forwards_the_checked_out_base(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")

    assert (await tree.integrate()).result == "merged"
    assert log(repo)[0] == "Add b"
    assert (repo / "b.txt").read_text() == "two\n"
    assert git(repo, "status", "--porcelain") == ""


async def test_a_commits_time_is_read_from_the_repository(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    commit = git(repo, "rev-parse", "HEAD")
    seconds = int(git(repo, "show", "--no-patch", "--format=%ct", commit))
    assert await tree.find_commit_time(commit) == datetime.fromtimestamp(seconds, UTC)


async def test_integrate_with_nothing_new_is_merged(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    await tree.prepare(keep=False)
    assert (await tree.integrate()).result == "merged"


async def test_a_moved_base_is_rebased_onto_first_then_merged(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = await committed(tree, "b.txt", "two\n", "Add b")
    commit_file(repo, "c.txt", "three\n", "user's commit")

    assert (await tree.integrate()).result == "rebased"
    assert log(path)[:2] == ["Add b", "user's commit"]
    assert log(repo)[0] == "user's commit"

    assert (await tree.integrate()).result == "merged"
    assert log(repo)[:2] == ["Add b", "user's commit"]


async def test_a_conflicting_base_is_left_alone(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = await committed(tree, "a.txt", "orbit\n", "Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    before = git(repo, "rev-parse", "HEAD")

    merge = await tree.integrate()
    assert merge.result == "conflict"
    assert "a.txt" in merge.detail
    assert log(path)[0] == "Orbit edits a"
    assert git(path, "status", "--porcelain") == ""
    assert git(repo, "rev-parse", "HEAD") == before
    assert git(repo, "status", "--porcelain") == ""


async def test_a_checkout_with_changes_in_the_way_blocks_the_merge(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = await committed(tree, "a.txt", "orbit\n", "Orbit edits a")
    (repo / "a.txt").write_text("user's unsaved edit\n")

    merge = await tree.integrate()
    assert merge.result == "blocked"
    assert merge.detail
    assert (repo / "a.txt").read_text() == "user's unsaved edit\n"
    assert log(repo)[0] == "start"
    assert log(path)[0] == "Orbit edits a"

    git(repo, "checkout", "--", "a.txt")
    assert (await tree.integrate()).result == "merged"
    assert log(repo)[0] == "Orbit edits a"


async def test_a_base_no_longer_checked_out_is_moved_without_touching_the_checkout(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    git(repo, "checkout", "-q", "-b", "elsewhere")
    (path / "b.txt").write_text("two\n")
    await tree.commit("Add b")

    assert (await tree.integrate()).result == "merged"
    assert log(repo, "main")[0] == "Add b"
    assert not (repo / "b.txt").exists()


async def test_a_detached_checkout_has_no_base_to_merge_into(repo: Path, state: Path) -> None:
    git(repo, "checkout", "-q", "--detach")
    tree = checkout_tree(repo, state)
    await tree.prepare(keep=False)
    assert (await tree.integrate()).result == "detached"
    assert await tree.leftovers() == []


async def test_prepare_catches_up_with_a_base_that_moved_ahead(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    commit_file(repo, "c.txt", "three\n", "user's commit")
    await tree.prepare(keep=False)
    assert log(path)[0] == "user's commit"


async def test_prepare_rebases_unmerged_work_onto_a_moved_base(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = await committed(tree, "b.txt", "two\n", "Add b")
    commit_file(repo, "c.txt", "three\n", "user's commit")
    await tree.prepare(keep=False)
    assert log(path)[:2] == ["Add b", "user's commit"]


async def test_leftovers_report_unmerged_commits_and_stashed_work(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    assert await tree.leftovers() == []
    path = await committed(tree, "a.txt", "orbit\n", "Orbit edits a")
    (repo / "a.txt").write_text("in the way\n")
    await tree.integrate()
    (path / "b.txt").write_text("half done\n")
    await tree.prepare(keep=False)

    notes = await tree.leftovers()
    assert len(notes) == 2
    assert "1 commit" in notes[0] and "orbit/coder" in notes[0]
    assert "stash" in notes[1]


async def test_no_leftovers_once_everything_is_merged(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")
    await tree.integrate()
    assert await tree.leftovers() == []


async def test_setting_aside_the_tip_takes_its_commits_off_kept_under_a_ref(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    await committed(tree, "b.txt", "two\n", "Add b")
    tip = await tree.head()

    aside = await tree.set_aside(base, tip)

    assert aside == SetAside(f"refs/orbit/set-aside/{tip}", "replayed")
    assert await tree.head() == base
    assert git(repo, "rev-parse", aside.ref) == tip
    assert (await tree.integrate()).result == "merged"
    assert git(repo, "rev-parse", "HEAD") == base


async def test_setting_aside_onto_a_base_that_moved_since_the_tree_committed(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")
    tip = await tree.head()
    commit_file(repo, "c.txt", "three\n", "user's commit")
    moved = git(repo, "rev-parse", "HEAD")

    aside = await tree.set_aside(moved, tip)

    assert aside.replay == "replayed"
    assert await tree.head() == moved
    assert git(repo, "rev-parse", aside.ref) == tip


async def test_setting_aside_commits_beneath_replays_those_after_onto_the_start(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    await committed(tree, "b.txt", "two\n", "Add b")
    beneath = await tree.head()
    path = await committed(tree, "c.txt", "three\n", "Add c")
    tip = await tree.head()

    aside = await tree.set_aside(base, beneath)

    assert aside.replay == "replayed"
    assert log(path) == ["Add c", *log(repo)]
    assert not (path / "b.txt").exists()
    assert git(repo, "rev-parse", aside.ref) == tip


async def test_commits_that_conflict_without_those_set_aside_are_taken_off_too(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    await committed(tree, "b.txt", "two\n", "Add b")
    beneath = await tree.head()
    path = await committed(tree, "b.txt", "three\n", "Edit b")
    tip = await tree.head()

    aside = await tree.set_aside(base, beneath)

    assert aside.replay == "dropped"
    assert await tree.head() == base
    assert git(path, "status", "--porcelain") == ""
    assert git(repo, "rev-parse", aside.ref) == tip


async def test_commits_set_aside_are_brought_back_onto_a_base_that_moved(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = await committed(tree, "b.txt", "two\n", "Add b")
    tip = await tree.head()
    await tree.set_aside(base, tip)
    commit_file(repo, "c.txt", "three\n", "user's commit")
    await tree.prepare(keep=True)

    replay = await tree.replay_aside(base, tip)

    assert replay == "replayed"
    assert log(path)[:2] == ["Add b", "user's commit"]
    assert (await tree.integrate()).result == "merged"
    assert (repo / "b.txt").read_text() == "two\n"


async def test_commits_that_conflict_on_their_way_back_leave_the_tree_as_it_was(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = await committed(tree, "b.txt", "two\n", "Add b")
    tip = await tree.head()
    await tree.set_aside(base, tip)
    commit_file(repo, "b.txt", "other\n", "user's b")
    await tree.prepare(keep=True)
    before = await tree.head()

    replay = await tree.replay_aside(base, tip)

    assert replay == "dropped"
    assert await tree.head() == before
    assert git(path, "status", "--porcelain") == ""


async def test_commits_brought_back_for_a_fix_replay_as_they_were_when_they_can(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = await committed(tree, "b.txt", "two\n", "Add b")
    tip = await tree.head()
    await tree.set_aside(base, tip)
    commit_file(repo, "c.txt", "three\n", "user's commit")
    await tree.prepare(keep=True)

    restore = await tree.restore_aside(base, tip)

    assert restore == "replayed"
    assert log(path)[:2] == ["Add b", "user's commit"]
    assert git(path, "status", "--porcelain") == ""


async def test_commits_conflicting_on_their_way_back_for_a_fix_leave_their_conflicts_to_it(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = await committed(tree, "b.txt", "two\n", "Add b")
    (path / "d.txt").write_text("four\n")
    assert await tree.commit("Add d")
    tip = await tree.head()
    await tree.set_aside(base, tip)
    commit_file(repo, "b.txt", "other\n", "user's b")
    await tree.prepare(keep=True)
    before = await tree.head()

    restore = await tree.restore_aside(base, tip)

    assert restore == "applied"
    assert await tree.head() == before
    assert "<<<<<<<" in (path / "b.txt").read_text()
    assert (path / "d.txt").read_text() == "four\n"
    assert git(path, "diff", "--name-only", "--diff-filter=U") == "b.txt"
    assert await tree.commit("Resolve b")
    assert git(path, "status", "--porcelain") == ""


async def test_commits_that_apply_cleanly_squashed_come_back_for_a_fix_as_changes(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = await committed(tree, "b.txt", "two\n", "Add b")
    (path / "b.txt").write_text("other\n")
    (path / "d.txt").write_text("four\n")
    assert await tree.commit("Settle b, add d")
    tip = await tree.head()
    await tree.set_aside(base, tip)
    commit_file(repo, "b.txt", "other\n", "user's b")
    await tree.prepare(keep=True)
    before = await tree.head()

    restore = await tree.restore_aside(base, tip)

    assert restore == "applied"
    assert await tree.head() == before
    assert (path / "b.txt").read_text() == "other\n"
    assert (path / "d.txt").read_text() == "four\n"
    assert git(path, "diff", "--name-only", "--diff-filter=U") == ""


async def test_commits_git_cant_bring_back_for_a_fix_leave_the_tree_as_it_was(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    base = git(repo, "rev-parse", "HEAD")
    path = await committed(tree, "b.txt", "two\n", "Add b")
    tip = await tree.head()
    await tree.set_aside(base, tip)
    commit_file(repo, "b.txt", "other\n", "user's b")
    await tree.prepare(keep=True)
    before = await tree.head()
    (path / "b.txt").write_text("unsaved\n")

    restore = await tree.restore_aside(base, tip)

    assert restore == "refused"
    assert await tree.head() == before
    assert (path / "b.txt").read_text() == "unsaved\n"
    assert git(path, "status", "--porcelain") == "M b.txt"


async def test_prepare_makes_the_coder_checkout_on_its_branch_at_the_base(
    repo: Path, state: Path
) -> None:
    path = Path(await checkout_tree(repo, state).prepare(keep=False))

    assert path == state / "checkouts" / "ws1" / "coder"
    assert git(path, "branch", "--show-current") == "orbit/coder"
    assert git(path, "rev-parse", "HEAD") == git(repo, "rev-parse", "HEAD")
    assert (path / "a.txt").read_text() == "one\n"
    assert git(repo, "status", "--porcelain") == ""
    assert not (repo / ".git" / "orbit" / "coder").exists()


async def test_nothing_in_the_coder_checkout_names_the_main_repository(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")
    await tree.integrate()
    path = Path(await tree.prepare(keep=False))

    assert not [
        file for file in files_under(path / ".git") if str(repo).encode() in file.read_bytes()
    ]


async def test_a_second_prepare_reuses_the_checkout_and_its_work(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    first = await committed(tree, "marker", "x", "marker")
    again = checkout_tree(repo, state)

    assert Path(await again.prepare(keep=False)) == first
    assert log(first)[0] == "marker"


async def test_landing_brings_the_new_base_into_the_mirror(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")

    assert (await tree.integrate()).result == "merged"
    mirror = state / "mirrors" / "ws1.git"
    assert git(mirror, "rev-parse", "refs/heads/main") == git(repo, "rev-parse", "HEAD")


async def test_a_conflict_aborts_the_rebase_in_the_checkout(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = await committed(tree, "a.txt", "orbit\n", "Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")

    assert (await tree.integrate()).result == "conflict"
    assert not (path / ".git" / "rebase-merge").exists()
    assert git(path, "branch", "--show-current") == "orbit/coder"


async def test_leftover_changes_are_stashed_in_the_checkout_unless_kept(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("half done\n")
    (path / "new.txt").write_text("new\n")

    await tree.prepare(keep=True)
    assert (path / "a.txt").read_text() == "half done\n"
    assert await tree.has_changes()

    await tree.prepare(keep=False)
    assert (path / "a.txt").read_text() == "one\n"
    assert not (path / "new.txt").exists()
    assert "orbit: unverified work" in git(path, "stash", "list")
    assert git(repo, "stash", "list") == ""
    assert any("stash" in note for note in await tree.leftovers())


async def test_leftovers_report_the_work_the_worktree_held_back_in_the_main_repository(
    repo: Path, state: Path
) -> None:
    git(repo, "checkout", "-q", "-b", "orbit/coder")
    commit_file(repo, "b.txt", "two\n", "Held back")
    git(repo, "checkout", "-q", "main")
    (repo / "a.txt").write_text("half done\n")
    git(repo, "stash", "push", "-q", "-m", "orbit: unverified work")
    tree = checkout_tree(repo, state)
    await tree.prepare(keep=False)

    notes = await tree.leftovers()
    assert len(notes) == 2
    assert "1 commit" in notes[0] and "orbit/coder" in notes[0]
    assert "stash" in notes[1]


async def test_leftovers_name_the_checkout_beside_the_main_repositorys_work(
    repo: Path, state: Path
) -> None:
    git(repo, "checkout", "-q", "-b", "orbit/coder")
    commit_file(repo, "b.txt", "two\n", "Held back")
    git(repo, "checkout", "-q", "main")
    (repo / "a.txt").write_text("half done\n")
    git(repo, "stash", "push", "-q", "-m", "orbit: unverified work")
    tree = checkout_tree(repo, state)
    path = await committed(tree, "c.txt", "three\n", "Add c")
    (path / "d.txt").write_text("half done\n")
    await tree.prepare(keep=False)

    notes = await tree.leftovers()
    assert len(notes) == 4
    checkout_unmerged, checkout_stashed, main_unmerged, main_stashed = notes
    assert checkout_unmerged != main_unmerged
    assert checkout_stashed != main_stashed
    assert str(path) in checkout_unmerged
    assert f"git -C {path} stash list" in checkout_stashed
    assert main_unmerged == "1 commit on orbit/coder not yet merged into main."
    assert main_stashed == "1 stash of unverified orbit work; see git stash list."


async def test_leftovers_with_the_base_unchanged_fetch_nothing(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = await committed(tree, "b.txt", "two\n", "Add b")
    fetched = [state / "mirrors" / "ws1.git" / "FETCH_HEAD", path / ".git" / "FETCH_HEAD"]
    before = [file.stat().st_mtime_ns for file in fetched]

    notes = await tree.leftovers()
    assert len(notes) == 1
    assert "1 commit" in notes[0] and "orbit/coder" in notes[0]
    assert [file.stat().st_mtime_ns for file in fetched] == before


async def test_leftovers_count_against_a_base_that_moved_since_the_last_fetch(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")
    git(repo, "merge", "-q", "--ff-only", "refs/orbit/coder")

    assert await tree.leftovers() == []


async def test_leftovers_count_against_a_base_the_checkout_has_not_fetched_yet(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")
    git(repo, "checkout", "-q", "-b", "dev")

    notes = await checkout_tree(repo, state).leftovers()
    assert len(notes) == 1
    assert "1 commit" in notes[0] and "dev" in notes[0]


async def test_prepare_aborts_a_rebase_an_earlier_run_left_in_the_checkout(
    repo: Path, state: Path
) -> None:
    path = await committed(checkout_tree(repo, state), "a.txt", "orbit\n", "Orbit edits a")
    before = git(path, "rev-parse", "HEAD")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    await GitMirror(state, "ws1", str(repo)).sync()
    git(path, "fetch", "-q", "origin")
    interrupted = subprocess.run(["git", "rebase", "-q", "origin/main"], cwd=path, check=False)
    assert interrupted.returncode != 0
    assert (path / ".git" / "rebase-merge").exists()

    assert Path(await checkout_tree(repo, state).prepare(keep=False)) == path
    assert not (path / ".git" / "rebase-merge").exists()
    assert git(path, "rev-parse", "HEAD") == before


async def test_the_checkouts_work_tree_answers_for_itself(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    assert not await tree.commit("nothing")
    (path / "build").mkdir()
    (path / "build" / "out.o").write_text("x")
    (path / "b.txt").write_text("two\n")

    assert await tree.untracked() == frozenset({"build/", "b.txt"})
    await tree.ignore(["build/"])
    assert await tree.untracked() == frozenset({"b.txt"})
    assert await tree.commit("Add b")
    assert await tree.head() == git(path, "rev-parse", "HEAD")
    assert not await tree.has_changes()
    assert "build/" in (path / ".git" / "info" / "exclude").read_text()
    assert "build/" not in (repo / ".git" / "info" / "exclude").read_text()


async def test_the_work_tree_before_the_checkout_is_made_raises_a_tree_failure(
    repo: Path, state: Path
) -> None:
    with pytest.raises(TreeFailed, match="isn't there"):
        await checkout_tree(repo, state).head()


async def test_the_work_base_found_is_the_commit_the_checkout_caught_up_to_after_the_base_moved_on(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    commit_file(repo, "b.txt", "two\n", "Add b")
    caught_up = git(repo, "rev-parse", "HEAD")
    path = Path(await tree.prepare(keep=False))
    commit_file(path, "c.txt", "three\n", "The agent's own commit")
    commit_file(repo, "d.txt", "four\n", "Add d")

    assert await tree.find_work_base() == caught_up
    assert await tree.base_commit() != caught_up


async def test_the_work_base_found_follows_the_checkouts_head_moved_since_it_was_prepared(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add b")
    path = Path(await tree.prepare(keep=False))
    git(path, "reset", "-q", "--hard", start)

    assert await tree.find_work_base() == start


async def test_finding_the_work_base_before_the_checkout_is_made_raises_a_tree_failure(
    repo: Path, state: Path
) -> None:
    with pytest.raises(TreeFailed, match="isn't there"):
        await checkout_tree(repo, state).find_work_base()


async def test_history_and_copies_come_from_the_main_repository(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "Add b")
    end = git(repo, "rev-parse", "HEAD")

    assert await tree.base_commit() == end
    assert "Add b" in await tree.show([end])
    assert await tree.messages([end]) == ["Add b"]
    assert await tree.landed_since(start) == ["Add b"]
    assert await tree.changed_files(start, end) == ["b.txt"]
    assert [commit.subject for commit in await tree.list_commits(start, end)] == ["Add b"]
    assert await tree.tracked_files(end) == ["a.txt", "b.txt"]
    assert await tree.read_files(end, ["b.txt"]) == {"b.txt": "two"}
    assert await tree.read_tracked(end, ["b.txt"]) == [TrackedFile("b.txt", "file", b"two\n")]
    assert await tree.read_blob_ids(end) == {
        path: git(repo, "rev-parse", f"{end}:{path}") for path in ("a.txt", "b.txt")
    }
    copy = await tree.copy(end)
    assert (Path(copy) / "b.txt").read_text() == "two\n"
    assert await tree.copies() == []
    await tree.drop_copy(copy)
    assert not Path(copy).exists()


async def test_setup_runs_in_the_checkout_once_and_after_a_swap(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state, Setup(command=("sh", "-c", "echo x >> ran.txt")))
    path = Path(await tree.prepare(keep=False))
    await tree.prepare(keep=True)
    assert (path / "ran.txt").read_text() == "x\n"

    tree.use_setup(Setup(command=("sh", "-c", "echo y >> ran.txt")))
    assert tree.setup == Setup(command=("sh", "-c", "echo y >> ran.txt"))
    await tree.prepare(keep=True)
    assert (path / "ran.txt").read_text() == "x\ny\n"
    assert (path / ".git" / "coder.synced").exists()


async def test_the_checkouts_setup_runs_with_the_runner_its_given(repo: Path, state: Path) -> None:
    setup = Setup(command=("orbit-no-such-command",))
    ran: list[tuple[Setup, str]] = []

    async def run(setup: Setup, path: str) -> str | None:
        ran.append((setup, path))
        return None

    tree = checkout_tree(repo, state, setup)
    tree.use_setup_runners(SetupRunners(run, refuse_setup, mark_beside_orbit))
    path = await tree.prepare(keep=False)
    await tree.prepare(keep=False)

    assert ran == [(setup, path)]


async def test_setting_the_checkout_up_again_runs_only_on_an_image_marked_anew(
    repo: Path, state: Path
) -> None:
    setup = Setup(command=("orbit-no-such-command",))
    ran: list[str] = []
    marks: list[str | None] = [None, None, "sha256:slice-protoc", "sha256:slice-protoc"]

    async def run(setup: Setup, path: str) -> str | None:
        ran.append(path)
        return None

    async def mark(path: str) -> str | None:
        return marks.pop(0)

    tree = checkout_tree(repo, state, setup)
    tree.use_setup_runners(SetupRunners(run, refuse_setup, mark))
    path = await tree.prepare(keep=False)
    for _ in range(3):
        await tree.set_up()

    assert ran == [path, path]


async def test_setting_up_a_checkout_never_prepared_fails(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state, Setup(command=("uv", "sync")))
    with pytest.raises(TreeFailed, match="prepare it first"):
        await tree.set_up()


async def test_a_setup_its_runner_says_failed_fails_the_prepare_and_runs_again(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state, Setup(command=("uv", "sync")))
    tree.use_setup_runners(SetupRunners(refuse_setup, refuse_setup, mark_beside_orbit))
    for _ in range(2):
        with pytest.raises(TreeFailed, match=r"^Setting up the coder's tree failed: no network$"):
            await tree.prepare(keep=False)


async def test_a_setup_that_sets_untrusted_config_is_refused_before_git_runs_again(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    marker, hooks = tmp_path / "ran", tmp_path / "hooks"
    install_marker_hooks(hooks, marker)

    async def tamper(setup: Setup, path: str) -> str | None:
        git(Path(path), "config", "core.hooksPath", str(hooks))
        return None

    tree = checkout_tree(repo, state, Setup(command=("uv", "sync")))
    tree.use_setup_runners(SetupRunners(tamper, refuse_setup, mark_beside_orbit))
    with pytest.raises(TreeFailed, match=r"doesn't trust: core\.hookspath"):
        await tree.prepare(keep=False)
    assert not marker.exists()


async def test_history_reads_see_the_checkouts_commits_before_they_land(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    await committed(tree, "b.txt", "two\n", "Add b")
    head = await tree.head()

    commits = await tree.list_commits(start, head)
    assert [commit.subject for commit in commits] == ["Add b"]
    assert await tree.messages([commits[0].id]) == ["Add b"]
    assert await tree.changed_files(start, head) == ["b.txt"]
    assert "+two" in await tree.show([commits[0].id])
    assert log(repo)[0] == "start"


async def test_history_reads_see_the_checkouts_work_once_rebased_onto_a_moved_base(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")
    commit_file(repo, "c.txt", "three\n", "user's commit")
    base = git(repo, "rev-parse", "HEAD")

    assert (await tree.integrate()).result == "rebased"
    head = await tree.head()
    assert [commit.subject for commit in await tree.list_commits(base, head)] == ["Add b"]


async def test_history_reads_see_a_commit_the_agent_made_itself(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    env = {**os.environ, **await pin_config(path)}
    for args in (("add", "b.txt"), ("commit", "-q", "-m", "Agent's own")):
        subprocess.run(["git", *args], cwd=path, env=env, check=True, capture_output=True)

    assert not await tree.commit("x")
    commits = await tree.list_commits(start, await tree.head())
    assert [commit.subject for commit in commits] == ["Agent's own"]


async def test_history_reads_see_a_commit_on_a_branch_the_agent_switched_to(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    path = Path(await tree.prepare(keep=False))
    (path / "b.txt").write_text("two\n")
    env = {**os.environ, **await pin_config(path)}
    for args in (
        ("checkout", "-q", "-b", "wip"),
        ("add", "b.txt"),
        ("commit", "-q", "-m", "On wip"),
    ):
        subprocess.run(["git", *args], cwd=path, env=env, check=True, capture_output=True)

    assert not await tree.commit("x")
    commits = await tree.list_commits(start, await tree.head())
    assert [commit.subject for commit in commits] == ["On wip"]
    assert git(repo, "rev-parse", "refs/orbit/coder") == start


async def test_history_reads_see_a_commit_made_on_a_detached_head(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    path = Path(await tree.prepare(keep=False))
    env = {**os.environ, **await pin_config(path)}
    subprocess.run(
        ["git", "checkout", "-q", "--detach"], cwd=path, env=env, check=True, capture_output=True
    )
    (path / "b.txt").write_text("two\n")

    assert await tree.commit("y")
    commits = await tree.list_commits(start, await tree.head())
    assert [commit.subject for commit in commits] == ["y"]


async def test_history_reads_see_the_checkouts_work_once_prepare_rebased_it(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    await committed(tree, "b.txt", "two\n", "Add b")
    before = await tree.head()
    commit_file(repo, "c.txt", "three\n", "user's commit")

    await tree.prepare(keep=True)
    head = await tree.head()
    assert head != before
    commits = await tree.list_commits(git(repo, "rev-parse", "HEAD"), head)
    assert [commit.subject for commit in commits] == ["Add b"]


HOOKS = ("pre-commit", "post-commit", "pre-rebase", "post-rewrite", "reference-transaction")

TreeCall = Callable[[CheckoutCoderTree], Awaitable[object]]


def install_marker_hooks(hooks: Path, marker: Path) -> None:
    hooks.mkdir(exist_ok=True)
    for name in HOOKS:
        hook = hooks / name
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
        hook.chmod(0o755)


async def test_committing_stashing_and_rebasing_run_none_of_the_checkouts_hooks(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    marker = tmp_path / "hooked"
    install_marker_hooks(path / ".git" / "hooks", marker)

    (path / "b.txt").write_text("two\n")
    assert await tree.commit("Add b")
    (path / "c.txt").write_text("half done\n")
    await tree.prepare(keep=False)
    commit_file(repo, "d.txt", "four\n", "user's commit")
    assert (await tree.integrate()).result == "rebased"

    assert "orbit: unverified work" in git(path, "stash", "list")
    assert log(path)[:2] == ["Add b", "user's commit"]
    assert not marker.exists()


Arrange = Callable[[CheckoutCoderTree, Path, Path, Path], Awaitable[TreeCall]]


def hook_the_checkout_globally(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, path: Path) -> Path:
    marker = tmp_path / "ran"
    hooks = tmp_path / "global-hooks"
    install_marker_hooks(hooks, marker)
    included = tmp_path / "hooked.gitconfig"
    included.write_text(f"[core]\n\thooksPath = {hooks}\n\tfsmonitor = {hooks / HOOKS[0]}\n")
    config = tmp_path / "global.gitconfig"
    config.write_text(f'[includeIf "gitdir:{path}/"]\n\tpath = {included}\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    return marker


async def arrange_has_changes(
    tree: CheckoutCoderTree, repo: Path, path: Path, state: Path
) -> TreeCall:
    (path / "c.txt").write_text("half done\n")
    return lambda tree: tree.has_changes()


async def arrange_untracked(
    tree: CheckoutCoderTree, repo: Path, path: Path, state: Path
) -> TreeCall:
    (path / "c.txt").write_text("half done\n")
    return lambda tree: tree.untracked()


async def arrange_leftovers(
    tree: CheckoutCoderTree, repo: Path, path: Path, state: Path
) -> TreeCall:
    commit_file(repo, "d.txt", "four\n", "user's commit")
    return lambda tree: tree.leftovers()


async def arrange_dirty_prepare(
    tree: CheckoutCoderTree, repo: Path, path: Path, state: Path
) -> TreeCall:
    (path / "c.txt").write_text("half done\n")
    commit_file(repo, "d.txt", "four\n", "user's commit")
    return lambda tree: tree.prepare(keep=False)


async def arrange_integrate(
    tree: CheckoutCoderTree, repo: Path, path: Path, state: Path
) -> TreeCall:
    (path / "b.txt").write_text("two\n")
    assert await tree.commit("Add b")
    commit_file(repo, "d.txt", "four\n", "user's commit")
    return lambda tree: tree.integrate()


async def arrange_interrupted_rebase(
    tree: CheckoutCoderTree, repo: Path, path: Path, state: Path
) -> TreeCall:
    (path / "a.txt").write_text("orbit\n")
    assert await tree.commit("Orbit edits a")
    commit_file(repo, "a.txt", "user\n", "user edits a")
    await GitMirror(state, "ws1", str(repo)).sync()
    git(path, "fetch", "-q", "origin")
    interrupted = subprocess.run(["git", "rebase", "-q", "origin/main"], cwd=path, check=False)
    assert interrupted.returncode != 0
    return lambda tree: tree.prepare(keep=False)


@pytest.mark.parametrize(
    "arrange",
    [
        arrange_has_changes,
        arrange_untracked,
        arrange_leftovers,
        arrange_dirty_prepare,
        arrange_integrate,
        arrange_interrupted_rebase,
    ],
    ids=["has_changes", "untracked", "leftovers", "dirty-prepare", "integrate", "abort-rebase"],
)
async def test_the_users_global_hooks_and_fsmonitor_never_run_in_the_checkout(
    repo: Path, state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arrange: Arrange
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    call = await arrange(tree, repo, path, state)
    marker = hook_the_checkout_globally(monkeypatch, tmp_path, path)

    await call(tree)

    assert not marker.exists()


async def test_the_users_global_hooks_and_fsmonitor_run_for_plain_git_in_the_checkout(
    repo: Path, state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    (path / "c.txt").write_text("half done\n")
    marker = hook_the_checkout_globally(monkeypatch, tmp_path, path)
    commit_file(repo, "d.txt", "four\n", "user's commit")
    mirror = await GitMirror(state, "ws1", str(repo)).sync()

    git(path, "status")
    assert marker.exists()
    marker.unlink()
    git(path, "fetch", "-q", mirror, "+refs/heads/*:refs/remotes/origin/*")
    assert marker.exists()


UNTRUSTED_CALLS: dict[str, TreeCall] = {
    "commit": lambda tree: tree.commit("the work"),
    "has_changes": lambda tree: tree.has_changes(),
    "prepare": lambda tree: tree.prepare(keep=False),
    "leftovers": lambda tree: tree.leftovers(),
}


async def find_refusal(tree: CheckoutCoderTree, call: TreeCall) -> str:
    try:
        await call(tree)
    except TreeFailed as refused:
        return str(refused)
    return "no refusal"


async def test_a_checkout_whose_config_sets_untrusted_keys_is_refused(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    marker = tmp_path / "ran"
    hooks = tmp_path / "hooks"
    install_marker_hooks(hooks, marker)
    (path / "a.txt").write_text("changed\n")

    for key in ["core.fsmonitor", "core.hooksPath"]:
        git(path, "config", key, str(hooks if key == "core.hooksPath" else hooks / HOOKS[0]))
        for name, call in UNTRUSTED_CALLS.items():
            refusal = await find_refusal(tree, call)
            assert f"doesn't trust: {key.lower()}" in refusal, f"{key}, {name}: {refusal}"
            assert not marker.exists(), f"{key}, {name} ran a hook"
        git(path, "config", "--unset", key)


async def test_catching_up_fetches_from_the_mirror_whatever_the_checkouts_origin_names(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = await committed(tree, "b.txt", "two\n", "Add b")
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(repo), str(other))
    git(other, "checkout", "-q", "-b", "planted")
    commit_file(other, "x.txt", "planted\n", "planted commit")
    git(path, "remote", "set-url", "origin", str(other))
    commit_file(repo, "c.txt", "three\n", "user's commit")

    assert (await tree.integrate()).result == "rebased"
    assert (await tree.integrate()).result == "merged"
    commit_file(repo, "d.txt", "four\n", "another user's commit")
    await tree.prepare(keep=False)

    assert log(path)[0] == "another user's commit"
    refs = git(path, "for-each-ref", "--format=%(refname)")
    assert "planted" not in refs
    assert "planted commit" not in git(path, "log", "--all", "--format=%s")


def bump_submodule(repo: Path, library: Path, message: str) -> None:
    commit_file(library, "lib.txt", f"{message}\n", message)
    git(repo / "lib", "fetch", "-q", "origin")
    git(repo / "lib", "checkout", "-q", "origin/main")
    git(repo, "commit", "-q", "-am", f"Bump lib: {message}")


def plant_module(path: Path, origin: Path) -> Path:
    module = path / ".git" / "modules" / "lib"
    git(path, "init", "-q", "--bare", str(module))
    git(module, "config", "remote.origin.url", str(origin))
    git(module, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
    return module


def bump_planted_submodule(repo: Path, library: Path, planted: Path, message: str) -> None:
    bump_submodule(repo, library, message)
    git(planted, "fetch", "-q", "origin")
    git(planted, "branch", "-q", "-f", "main", "origin/main")


async def arrange_planted_module(
    repo: Path, state: Path, tmp_path: Path
) -> tuple[CheckoutCoderTree, Path, Path, Path, Path]:
    library = init_repo(tmp_path / "library")
    commit_file(library, "lib.txt", "one\n", "lib start")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(library), "lib")
    git(repo, "commit", "-q", "-m", "Add lib")
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    bump_submodule(repo, library, "lib two")
    planted = tmp_path / "planted"
    git(tmp_path, "clone", "-q", str(library), str(planted))
    git(planted, "checkout", "-q", "-b", "planted")
    commit_file(planted, "x.txt", "planted\n", "planted commit")
    module = plant_module(path, planted)
    await tree.prepare(keep=False)
    bump_planted_submodule(repo, library, planted, "lib three")
    return tree, path, module, library, planted


async def test_catching_up_fetches_nothing_into_a_planted_submodule_a_plain_fetch_recurses_into(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    tree, path, module, library, planted = await arrange_planted_module(repo, state, tmp_path)

    assert log(path)[0] == "Bump lib: lib two"
    assert (await tree.integrate()).result == "merged"

    assert git(module, "for-each-ref") == ""
    assert git(module, "count-objects", "-v").splitlines()[:3] == [
        "count: 0",
        "size: 0",
        "in-pack: 0",
    ]

    bump_planted_submodule(repo, library, planted, "lib four")
    mirror = await GitMirror(state, "ws1", str(repo)).sync()
    git(path, "fetch", "-q", mirror, "+refs/heads/*:refs/remotes/origin/*")

    assert "refs/remotes/origin/planted" in git(module, "for-each-ref")
    assert git(module, "count-objects", "-v").splitlines()[0] != "count: 0"


async def test_catching_up_fetches_nothing_into_submodules_the_checkouts_gitmodules_recurses(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    library = init_repo(tmp_path / "library")
    commit_file(library, "lib.txt", "one\n", "lib start")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(library), "lib")
    git(repo, "commit", "-q", "-m", "Add lib")
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    planted = tmp_path / "planted"
    git(tmp_path, "clone", "-q", str(library), str(planted))
    commit_file(planted, "x.txt", "planted\n", "planted commit")
    module = plant_module(path, planted)
    git(module, "config", "core.bare", "false")
    git(module, "config", "core.worktree", "../../../lib")
    (path / "lib" / ".git").write_text("gitdir: ../.git/modules/lib\n")
    git(path, "config", "-f", ".gitmodules", "submodule.lib.fetchRecurseSubmodules", "true")
    git(path, "commit", "-q", "-am", "Recurse into lib")
    commit_file(repo, "c.txt", "three\n", "user's commit")

    assert (await tree.integrate()).result == "rebased"
    commit_file(repo, "d.txt", "four\n", "another user's commit")
    await tree.prepare(keep=False)

    assert log(path)[0] == "Recurse into lib"
    assert git(module, "for-each-ref") == ""
    assert git(module, "count-objects", "-v").splitlines()[:3] == [
        "count: 0",
        "size: 0",
        "in-pack: 0",
    ]


async def test_ignore_refuses_an_exclude_file_symlinked_outside(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    secret = tmp_path / "id_ed25519"
    secret.write_text("PRIVATE KEY\n")
    exclude = path / ".git" / "info" / "exclude"
    exclude.unlink(missing_ok=True)
    exclude.symlink_to(secret)

    with pytest.raises(TreeFailed, match="isn't a file of its own"):
        await tree.ignore(["build/"])

    assert secret.read_text() == "PRIVATE KEY\n"
    copied = [
        file
        for file in files_under(path)
        if not file.is_symlink() and "PRIVATE KEY" in file.read_text(errors="replace")
    ]
    assert copied == []


def test_ignore_refuses_an_info_directory_symlinked_outside(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    (tree / ".git").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (tree / ".git" / "info").symlink_to(outside, target_is_directory=True)

    with pytest.raises(TreeFailed, match="isn't a file of its own"):
        ignore_in(tree, ["build/"])

    assert list(outside.iterdir()) == []


def test_ignore_writes_a_missing_exclude_file_in_the_checkout(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()

    ignore_in(tmp_path, ["build/"])

    assert "build/" in (tmp_path / ".git" / "info" / "exclude").read_text().splitlines()


async def test_prepare_refuses_a_setup_stamp_symlinked_outside(
    repo: Path, state: Path, tmp_path: Path
) -> None:
    tree = checkout_tree(repo, state, Setup(command=("true",)))
    path = Path(await tree.prepare(keep=False))
    outside = tmp_path / "outside.txt"
    outside.write_text("the user's file\n")
    stamp = path / ".git" / "coder.synced"
    stamp.unlink()
    stamp.symlink_to(outside)
    tree.use_setup(Setup(command=("sh", "-c", "true")))

    with pytest.raises(TreeFailed, match="isn't a file of its own"):
        await tree.prepare(keep=True)

    assert outside.read_text() == "the user's file\n"


def test_a_stamp_that_isnt_a_file_is_refused_when_recorded(tmp_path: Path) -> None:
    (tmp_path / ".git" / "coder.synced").mkdir(parents=True)
    with pytest.raises(TreeFailed, match="isn't a file of its own"):
        write_stamp(tmp_path, "digest")


def test_a_stamp_that_cant_be_decoded_raises_a_tree_failure(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "coder.synced").write_bytes(b"\xff")
    with pytest.raises(TreeFailed, match="Couldn't read the setup record"):
        read_stamp(tmp_path)


def test_a_recorded_stamp_reads_back(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    write_stamp(tmp_path, "digest")
    assert read_stamp(tmp_path) == "digest"


def test_an_exclude_file_that_cant_be_decoded_raises_a_tree_failure(tmp_path: Path) -> None:
    (tmp_path / ".git" / "info").mkdir(parents=True)
    (tmp_path / ".git" / "info" / "exclude").write_bytes(b"\xff")
    with pytest.raises(TreeFailed, match="Couldn't ignore files"):
        ignore_in(tmp_path, ["build/"])


def test_excludes_go_under_the_given_header_in_the_file_under_the_given_root(
    tmp_path: Path,
) -> None:
    add_excludes(tmp_path, Path("info") / "exclude", "# Mine:", ["b/", "a/"])
    add_excludes(tmp_path, Path("info") / "exclude", "# Mine:", ["a/"])

    assert (tmp_path / "info" / "exclude").read_text() == "# Mine:\na/\nb/\n"


def test_unignoring_removes_orbits_line_and_keeps_the_rest(tmp_path: Path) -> None:
    exclude = tmp_path / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True)
    exclude.write_text(f"*.log\n{IGNORE_HEADER}\nbuild/\ndist/\n")

    drop_ignores_in(tmp_path, ["build/"])

    assert exclude.read_text() == f"*.log\n{IGNORE_HEADER}\ndist/\n"


@pytest.mark.parametrize(
    ("relative", "touch"),
    [
        (".git/coder.synced", lambda tree: read_stamp(tree)),
        (".git/coder.synced", lambda tree: write_stamp(tree, "digest")),
        (".git/info/exclude", lambda tree: ignore_in(tree, ["build/"])),
        (".git/info/exclude", lambda tree: drop_ignores_in(tree, ["build/"])),
    ],
)
def test_a_git_directory_symlinked_outside_is_refused_naming_the_checkout_and_its_file(
    tmp_path: Path, relative: str, touch: Callable[[Path], object]
) -> None:
    tree = tmp_path / "tree"
    tree.mkdir()
    outside = tmp_path / "outside"
    (outside / "info").mkdir(parents=True)
    (tree / ".git").symlink_to(outside, target_is_directory=True)

    with pytest.raises(TreeFailed) as refused:
        touch(tree)

    assert str(refused.value) == word_not_own_file(str(tree), relative)
    assert sorted(file.name for file in outside.iterdir()) == ["info"]
    assert list((outside / "info").iterdir()) == []


@pytest.mark.parametrize(
    ("relative", "message", "touch"),
    [
        (".git/coder.synced", "Couldn't read the setup record in", lambda tree: read_stamp(tree)),
        (
            ".git/coder.synced",
            "Couldn't record the setup in",
            lambda tree: write_stamp(tree, "digest"),
        ),
        (".git/info/exclude", "Couldn't ignore files in", lambda tree: ignore_in(tree, ["b/"])),
        (
            ".git/info/exclude",
            "Couldn't stop ignoring files in",
            lambda tree: drop_ignores_in(tree, ["b/"]),
        ),
    ],
)
def test_a_checkout_that_cant_be_opened_fails_naming_the_file_and_the_cause(
    tmp_path: Path, relative: str, message: str, touch: Callable[[Path], object]
) -> None:
    tree = tmp_path / "gone"

    with pytest.raises(TreeFailed) as failed:
        touch(tree)

    assert str(failed.value) == f"{message} {tree / relative}: {os.strerror(errno.ENOENT)}"


def test_ignore_adds_each_path_once_after_the_lines_already_there(tmp_path: Path) -> None:
    exclude = tmp_path / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True)
    exclude.write_text("*.log\n")

    ignore_in(tmp_path, ["build/"])
    ignore_in(tmp_path, ["build/"])

    assert exclude.read_text() == f"*.log\n{IGNORE_HEADER}\nbuild/\n"


async def test_saved_work_holds_the_changes_under_its_ref_in_the_repository_and_mirror(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    (path / "a.txt").write_text("changed\n")
    (path / "new.txt").write_text("new\n")
    status = git(path, "status", "--porcelain")

    commit = await tree.save_work("refs/orbit/appeals/A1")

    assert git(repo, "rev-parse", "refs/orbit/appeals/A1") == commit
    assert git(state / "mirrors" / "ws1.git", "rev-parse", "refs/orbit/appeals/A1") == commit
    assert git(repo, "show", f"{commit}:a.txt") == "changed"
    assert git(repo, "show", f"{commit}:new.txt") == "new"
    assert git(repo, "rev-parse", f"{commit}^") == git(path, "rev-parse", "HEAD")
    assert git(path, "status", "--porcelain") == status
    checkouts = GitCheckouts(state, lambda _: GitMirror(state, "ws1", str(repo)))
    made = await checkouts.make("ws1", commit, "copy-1")
    assert (Path(made) / "new.txt").read_text() == "new\n"


async def test_dropped_work_is_gone_from_the_repository_and_the_mirror(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))
    (path / "new.txt").write_text("new\n")
    await tree.save_work("refs/orbit/appeals/A1")

    await tree.drop_work("refs/orbit/appeals/A1")

    mirror = state / "mirrors" / "ws1.git"
    for repository in (repo, mirror):
        assert git(repository, "for-each-ref", "refs/orbit/appeals/") == ""
    assert (path / "new.txt").read_text() == "new\n"


async def test_work_refs_are_listed_from_the_repository_and_the_mirror(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    await tree.prepare(keep=False)
    commit = await tree.save_work("refs/orbit/appeals/A1")
    git(repo, "update-ref", "-d", "refs/orbit/appeals/A1")
    git(repo, "update-ref", "refs/orbit/appeals/A2", commit)
    git(repo, "update-ref", "refs/orbit/coder-kept", commit)

    listed = await tree.list_work_refs()

    assert listed == ["refs/orbit/appeals/A1", "refs/orbit/appeals/A2"]


async def test_work_refs_with_no_mirror_yet_are_listed_and_dropped_in_the_repository(
    repo: Path, state: Path
) -> None:
    tree = checkout_tree(repo, state)
    git(repo, "update-ref", "refs/orbit/appeals/A3", "HEAD")

    listed = await tree.list_work_refs()
    await tree.drop_work("refs/orbit/appeals/A3")

    assert listed == ["refs/orbit/appeals/A3"]
    assert git(repo, "for-each-ref", "refs/orbit/appeals/") == ""
    assert not (state / "mirrors" / "ws1.git").exists()


async def test_work_git_cant_drop_fails_saying_why(repo: Path, state: Path) -> None:
    tree = checkout_tree(repo, state)
    await tree.prepare(keep=False)
    await tree.save_work("refs/orbit/appeals/A1")
    (repo / ".git" / "refs" / "orbit" / "appeals" / "A1.lock").write_text("")

    with pytest.raises(TreeFailed, match="A1"):
        await tree.drop_work("refs/orbit/appeals/A1")


async def test_work_with_no_room_for_its_index_isnt_saved_and_says_why(
    repo: Path, state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = checkout_tree(repo, state)
    await tree.prepare(keep=False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "gone"))

    with pytest.raises(TreeFailed, match="Couldn't make an index to commit"):
        await tree.save_work("refs/orbit/appeals/A1")
