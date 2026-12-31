import asyncio
import errno
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from orbit.agent.application.ports import (
    CheckoutFailed,
    Checkouts,
    CopyChanges,
    CopyFileReadFailed,
    FilesTooLarge,
    TreeFailed,
)
from orbit.agent.domain.coder_tree import word_not_own_file
from orbit.agent.domain.command_endings import FileEnds
from orbit.agent.external import confined_files, git_checkouts, git_tree
from orbit.agent.external.git import GitResult
from orbit.agent.external.git import git as real_git
from orbit.agent.external.git_checkouts import (
    GitCheckouts,
    confine_checkout_errors,
    find_checkout_path,
    find_checkouts_dir,
)
from orbit.agent.external.git_mirror import PUBLISHED, PUBLISHED_HEAD, GitMirror
from orbit.agent.external.git_tree import read_git
from orbit.agent.external.pinned_config import PINNED_CONFIG
from orbit.protocol.privacy import TMP_DIRECTORY
from tests.git_repo import commit_file, git
from tests.loop_quiet import quiet_within
from tests.os_errors import DENIED, deny
from tests.waiting import eventually, pause_for

pytestmark = pytest.mark.usefixtures("git_identity")


def checkouts_of(repo: Path, state: Path) -> GitCheckouts:
    return GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))


def mirror_refs(state: Path) -> set[str]:
    mirror = state / "mirrors" / "ws1.git"
    return set(git(mirror, "for-each-ref", "--format=%(refname)", "refs/orbit").splitlines())


def files_under(directory: Path) -> list[Path]:
    return [path for path in directory.rglob("*") if path.is_file()]


def test_git_checkouts_is_a_checkouts_port(repo: Path, tmp_path: Path) -> None:
    checkouts: Checkouts = checkouts_of(repo, tmp_path / "state")

    assert checkouts is not None


async def test_make_checks_out_the_commit_borrowing_the_mirrors_objects(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "second")

    path = Path(await checkouts_of(repo, state).make("ws1", start, "run-1"))

    mirror = state / "mirrors" / "ws1.git"
    assert path == state / "checkouts" / "ws1" / "run-1"
    assert git(path, "rev-parse", "HEAD") == start
    assert (path / "a.txt").read_text() == "one\n"
    assert not (path / "b.txt").exists()
    alternates = (path / ".git" / "objects" / "info" / "alternates").read_text().strip()
    assert Path(alternates) == mirror / "objects"
    assert git(path, "config", "remote.origin.url") == str(mirror)
    assert git(path, "log", "--format=%s").splitlines() == ["start"]
    assert mirror_refs(state) == {"refs/orbit/checkouts/run-1"}


async def test_make_catches_an_existing_mirror_up_before_checking_out(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    await checkouts.make("ws1", "main", "run-1")
    commit_file(repo, "b.txt", "two\n", "second")
    head = git(repo, "rev-parse", "HEAD")

    run2 = Path(await checkouts.make("ws1", "main", "run-2"))
    run3 = Path(await checkouts.make("ws1", head, "run-3"))

    assert git(run2, "rev-parse", "HEAD") == head
    assert git(run3, "rev-parse", "HEAD") == head


async def test_nothing_in_a_checkout_names_the_main_repository(repo: Path, tmp_path: Path) -> None:
    path = Path(await checkouts_of(repo, tmp_path / "state").make("ws1", "main", "run-1"))

    assert not [
        file for file in files_under(path / ".git") if str(repo).encode() in file.read_bytes()
    ]


async def test_make_puts_the_checkout_on_a_new_branch_when_asked(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "coder", branch="orbit/coder"))

    assert git(path, "branch", "--show-current") == "orbit/coder"


async def test_a_checkouts_ref_keeps_its_objects_through_a_pruning_gc(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    git(repo, "switch", "-q", "-c", "feature")
    commit_file(repo, "b.txt", "two\n", "on feature")
    feature = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "main")
    path = Path(await checkouts_of(repo, state).make("ws1", feature, "run-1"))
    git(repo, "branch", "-D", "feature")
    mirror = state / "mirrors" / "ws1.git"

    git(mirror, "fetch", "--prune", "origin")
    git(mirror, "gc", "--quiet", "--prune=now")

    assert git(path, "log", "--format=%s").splitlines() == ["on feature", "start"]


async def test_make_refuses_a_name_in_use(repo: Path, tmp_path: Path) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    await checkouts.make("ws1", "main", "run-1")

    with pytest.raises(TreeFailed, match="already at"):
        await checkouts.make("ws1", "main", "run-1")


async def test_make_refuses_a_commit_the_mirror_lacks(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"

    with pytest.raises(CheckoutFailed, match="has no commit nope"):
        await checkouts_of(repo, state).make("ws1", "nope", "run-1")

    assert not (state / "checkouts").exists()


def publish_held_work(repo: Path) -> str:
    """Publish a commit on no branch of ``repo`` as the coder's checkout publishes held work, and
    return it."""
    git(repo, "checkout", "-q", "-b", "held")
    commit_file(repo, "held.txt", "held\n", "Held work")
    held = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", PUBLISHED, held)
    git(repo, "update-ref", PUBLISHED_HEAD, held)
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "-q", "-D", "held")
    return held


async def test_make_checks_out_held_work_on_no_branch_of_the_repository(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    await checkouts.make("ws1", "main", "first")
    held = publish_held_work(repo)

    path = Path(await checkouts.make("ws1", held, "fails-before-2"))

    assert git(path, "rev-parse", "HEAD") == held
    assert (path / "held.txt").read_text() == "held\n"


async def test_a_make_whose_mirror_cant_fetch_the_held_work_fails_as_orbits_own(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    await checkouts.make("ws1", "main", "first")
    before = set(git(state / "mirrors" / "ws1.git", "for-each-ref").splitlines())
    held = publish_held_work(repo)
    (repo / ".git" / "refs" / "orbit" / "coder").write_text(f"{'1' * 40}\n")

    with pytest.raises(CheckoutFailed, match="git fetch failed"):
        await checkouts.make("ws1", held, "fails-before-2")

    assert set(git(state / "mirrors" / "ws1.git", "for-each-ref").splitlines()) == before
    assert not (state / "checkouts" / "ws1" / "fails-before-2").exists()


async def test_a_checkout_that_fails_partway_is_deleted_with_its_ref(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)

    with pytest.raises(TreeFailed, match="git checkout failed"):
        await checkouts.make("ws1", "main", "run-1", branch="bad..branch")

    assert not (state / "checkouts" / "ws1" / "run-1").exists()
    assert mirror_refs(state) == set()
    assert await checkouts.make("ws1", "main", "run-1", branch="good")


async def test_make_raises_tree_failed_when_the_checkouts_folder_cant_be_made(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    (state / "checkouts").write_text("in the way")

    with pytest.raises(TreeFailed, match="Couldn't make") as raised:
        await checkouts_of(repo, state).make("ws1", "main", "run-1")

    message = str(raised.value)
    assert message.startswith(f"Couldn't make {state / 'checkouts' / 'ws1'}: ")
    assert "the checkout" not in message


@pytest.mark.parametrize(("workspace_id", "name"), [("ws1", "../x"), ("ws1", "a/b"), ("..", "x")])
async def test_names_that_arent_one_segment_are_refused_creating_nothing(
    repo: Path, tmp_path: Path, workspace_id: str, name: str
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)

    with pytest.raises(TreeFailed, match="can't name a checkout"):
        await checkouts.make(workspace_id, "main", name)
    with pytest.raises(TreeFailed, match="can't name a checkout"):
        await checkouts.find(workspace_id, name)

    assert not state.exists()


async def test_collect_commits_the_changes_and_keeps_the_commit_in_the_mirror(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    start = git(path, "rev-parse", "HEAD")
    (path / "a.txt").write_text("changed\n")
    (path / "new.txt").write_text("new\n")

    commit = await checkouts.collect(str(path), "the work")

    mirror = state / "mirrors" / "ws1.git"
    assert commit is not None
    assert git(path, "rev-parse", "HEAD^") == start
    assert git(mirror, "rev-parse", "refs/orbit/runs/run-1") == commit
    assert git(mirror, "show", "--format=", "--name-only", commit).splitlines() == [
        "a.txt",
        "new.txt",
    ]
    assert git(mirror, "log", "-1", "--format=%an %B", commit) == "Orbit the work"


async def test_collect_with_nothing_changed_returns_none(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    path = await checkouts.make("ws1", "main", "run-1")

    assert await checkouts.collect(path, "nothing") is None
    assert mirror_refs(state) == {"refs/orbit/checkouts/run-1"}


async def test_collect_refuses_a_path_that_isnt_a_checkout(repo: Path, tmp_path: Path) -> None:
    with pytest.raises(TreeFailed, match="isn't a checkout"):
        await checkouts_of(repo, tmp_path / "state").collect(str(repo), "work")


async def test_collect_raises_tree_failed_when_git_cant_tell_what_is_staged(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "run-1")

    async def broken_diff(
        cwd: Path | str, *args: str, feed: bytes | None, env: Mapping[str, str] | None
    ) -> GitResult:
        if args[0] == "diff":
            return GitResult(128, b"", b"fatal: broken index")
        return await real_git(cwd, *args, feed=feed, env=env)

    monkeypatch.setattr(git_tree, "git", broken_diff)

    with pytest.raises(TreeFailed, match="git diff failed: fatal: broken index"):
        await checkouts.collect(path, "work")


async def test_drop_deletes_the_checkout_and_its_refs_and_can_be_repeated(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    path = await checkouts.make("ws1", "main", "run-1")
    (Path(path) / "new.txt").write_text("new\n")
    await checkouts.collect(path, "work")

    await checkouts.drop(path)
    await checkouts.drop(path)

    assert list((state / "checkouts" / "ws1").iterdir()) == []
    assert mirror_refs(state) == set()
    assert await checkouts.find("ws1", "run-1") is None


async def test_drop_without_a_mirror_deletes_the_checkout(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    path = await checkouts.make("ws1", "main", "run-1")
    shutil.rmtree(state / "mirrors")

    await checkouts.drop(path)

    assert not Path(path).exists()


async def test_drop_raises_tree_failed_when_the_checkout_cant_be_deleted(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "run-1")

    def refuse(directory: Path, ignore_errors: bool = False) -> None:
        if not ignore_errors:
            raise deny(directory)

    monkeypatch.setattr(shutil, "rmtree", refuse)

    with pytest.raises(TreeFailed) as failed:
        await checkouts.drop(path)
    assert str(failed.value) == f"Couldn't delete {path}: {DENIED}"


async def test_a_checkout_file_that_cant_be_written_fails_naming_it_once_with_the_bare_reason(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "run-1")

    def refuse(tree: Path, relative: Path, text: str) -> None:
        raise deny(tree / relative)

    monkeypatch.setattr(git_checkouts, "write_confined", refuse)

    with pytest.raises(TreeFailed) as failed:
        await checkouts.write_files(path, {"notes.txt": "text"})
    assert str(failed.value) == f"Couldn't write notes.txt in {path}: {DENIED}"


async def test_find_returns_a_kept_checkout(repo: Path, tmp_path: Path) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "coder")

    assert await checkouts.find("ws1", "coder") == path
    assert await checkouts.find("ws1", "other") is None


async def test_a_checkout_whose_mirror_moved_fails_its_alternates_check(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    path = await checkouts.make("ws1", "main", "coder")
    mirror = state / "mirrors" / "ws1.git"
    mirror.rename(tmp_path / "moved.git")

    with pytest.raises(TreeFailed, match=str(mirror / "objects")):
        await checkouts.find("ws1", "coder")
    with pytest.raises(TreeFailed, match=str(mirror / "objects")):
        git_checkouts.check_alternates(Path(path))


async def test_make_fails_its_alternates_check_when_the_borrowed_objects_are_gone(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    real_clone = read_git

    async def clone_then_lose_the_objects(
        cwd: Path, *args: str, env: Mapping[str, str] | None = None
    ) -> str:
        output = await real_clone(cwd, *args, env=env)
        if args[0] == "checkout":
            (cwd / ".git" / "objects" / "info" / "alternates").write_text("/no/such/objects\n")
        return output

    monkeypatch.setattr(git_checkouts, "read_git", clone_then_lose_the_objects)

    with pytest.raises(TreeFailed, match="/no/such/objects"):
        await checkouts_of(repo, state).make("ws1", "main", "run-1")

    assert not (state / "checkouts" / "ws1" / "run-1").exists()


async def test_a_tree_that_borrows_nothing_isnt_a_shared_checkout(tmp_path: Path) -> None:
    with pytest.raises(TreeFailed, match="isn't a shared checkout"):
        git_checkouts.check_alternates(tmp_path)


def test_a_tree_that_isnt_there_fails_naming_its_alternates_file_and_the_cause(
    tmp_path: Path,
) -> None:
    path = tmp_path / "gone"
    with pytest.raises(TreeFailed) as failed:
        git_checkouts.check_alternates(path)

    assert str(failed.value) == (
        f"Couldn't read {path / git_checkouts.ALTERNATES}, so {path} isn't a shared checkout: "
        f"{os.strerror(errno.ENOENT)}"
    )


def test_an_alternates_file_that_cant_be_read_fails_naming_it_once_with_the_bare_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = tmp_path / git_checkouts.ALTERNATES

    def refuse(tree: Path, relative: Path) -> str:
        raise deny(tree / relative)

    monkeypatch.setattr(git_checkouts, "read_confined", refuse)

    with pytest.raises(TreeFailed) as failed:
        git_checkouts.check_alternates(tmp_path)

    assert str(failed.value) == (
        f"Couldn't read {listed}, so {tmp_path} isn't a shared checkout: {DENIED}"
    )


def test_a_symlinked_git_directory_is_refused_naming_the_checkout_and_its_alternates_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "tree"
    path.mkdir()
    outside = tmp_path / "outside"
    (outside / "objects" / "info").mkdir(parents=True)
    (outside / "objects" / "info" / "alternates").write_text("TOP-SECRET-LINE\n")
    (path / ".git").symlink_to(outside, target_is_directory=True)

    with pytest.raises(TreeFailed) as refused:
        git_checkouts.check_alternates(path)

    assert str(refused.value) == word_not_own_file(str(path), str(git_checkouts.ALTERNATES))


async def test_a_symlinked_alternates_file_is_refused_without_echoing_its_target(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "coder"))
    secret = tmp_path / "secret"
    secret.write_text("\nTOP-SECRET-LINE\n")
    alternates = path / git_checkouts.ALTERNATES
    alternates.unlink()
    alternates.symlink_to(secret)

    with pytest.raises(TreeFailed, match="isn't a file of its own") as refused:
        await checkouts.find("ws1", "coder")

    assert "TOP-SECRET-LINE" not in str(refused.value)


async def test_a_symlinked_object_info_directory_is_refused_without_echoing_its_target(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "coder"))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "alternates").write_text("TOP-SECRET-LINE\n")
    info = path / ".git" / "objects" / "info"
    shutil.rmtree(info)
    info.symlink_to(outside)

    with pytest.raises(TreeFailed, match="isn't a file of its own") as refused:
        await checkouts.find("ws1", "coder")

    assert "TOP-SECRET-LINE" not in str(refused.value)


async def test_a_fifo_alternates_file_is_refused_without_waiting_on_it(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "coder"))
    alternates = path / git_checkouts.ALTERNATES
    alternates.unlink()
    os.mkfifo(alternates)

    with pytest.raises(TreeFailed, match="isn't a file of its own"):
        await asyncio.wait_for(asyncio.to_thread(git_checkouts.check_alternates, path), 10)


async def test_an_alternates_file_that_isnt_text_isnt_a_shared_checkout(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "coder"))
    (path / git_checkouts.ALTERNATES).write_bytes(b"\xff\xfe\n")

    with pytest.raises(TreeFailed, match=r"Couldn't read .*isn't a shared checkout"):
        await checkouts.find("ws1", "coder")


async def test_a_make_cancelled_mid_checkout_leaves_nothing_and_the_name_free(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    checking_out = asyncio.Event()

    async def held_checkout(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
        if args[0] == "checkout":
            checking_out.set()
            await asyncio.Event().wait()
        return await read_git(cwd, *args, env=env)

    monkeypatch.setattr(git_checkouts, "read_git", held_checkout)
    making = asyncio.create_task(checkouts.make("ws1", "main", "run-1"))
    await asyncio.wait_for(checking_out.wait(), timeout=10)

    making.cancel()
    with pytest.raises(asyncio.CancelledError):
        await making

    assert await checkouts.find("ws1", "run-1") is None
    assert list((state / "checkouts" / "ws1").iterdir()) == []
    assert mirror_refs(state) == set()
    monkeypatch.setattr(git_checkouts, "read_git", read_git)
    assert await checkouts.make("ws1", "main", "run-1")


async def test_a_make_cancelled_as_it_writes_its_ref_leaves_no_ref(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    writing = asyncio.Event()

    async def held_ref_write(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
        output = await read_git(cwd, *args, env=env)
        if args[:2] == ("update-ref", "refs/orbit/checkouts/run-1"):
            writing.set()
            await asyncio.Event().wait()
        return output

    monkeypatch.setattr(git_checkouts, "read_git", held_ref_write)
    making = asyncio.create_task(checkouts.make("ws1", "main", "run-1"))
    await asyncio.wait_for(writing.wait(), timeout=10)

    making.cancel()
    with pytest.raises(asyncio.CancelledError):
        await making

    assert mirror_refs(state) == set()
    assert not (state / "checkouts" / "ws1" / "run-1").exists()


async def test_a_make_that_loses_its_name_to_another_checkout_leaves_that_ones_ref(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "second")
    await GitMirror(state, "ws1", str(repo)).sync()
    mirror = state / "mirrors" / "ws1.git"
    git(mirror, "update-ref", "refs/orbit/checkouts/run-1", start)
    real_clone = git_checkouts._clone

    async def clone_then_block_the_name(
        mirror: Path, target: Path, commit: str, branch: str | None
    ) -> None:
        await real_clone(mirror, target, commit, branch)
        (target.parent / "run-1").mkdir()
        (target.parent / "run-1" / "in-the-way").write_text("x")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(git_checkouts, "_clone", clone_then_block_the_name)
        with pytest.raises(TreeFailed, match="Couldn't make the checkout"):
            await checkouts.make("ws1", "main", "run-1")

    assert [path.name for path in (state / "checkouts" / "ws1").iterdir()] == ["run-1"]
    assert git(mirror, "rev-parse", "refs/orbit/checkouts/run-1") == start


async def test_a_make_whose_rename_fails_raises_tree_failed_leaving_no_ref(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    await GitMirror(state, "ws1", str(repo)).sync()

    def refuse(self: Path, target: Path) -> Path:
        raise OSError("No space left on device")

    monkeypatch.setattr(Path, "rename", refuse)

    with pytest.raises(TreeFailed, match="Couldn't make the checkout") as raised:
        await checkouts.make("ws1", "main", "run-1")

    target = state / "checkouts" / "ws1" / "run-1"
    assert str(raised.value).startswith(f"Couldn't make the checkout {target}: ")
    assert not target.exists()
    assert mirror_refs(state) == set()


async def test_two_makes_of_one_name_together_leave_one_checkout_kept_by_its_ref(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "second")

    results = await asyncio.gather(
        checkouts.make("ws1", start, "run-1"),
        checkouts.make("ws1", "main", "run-1"),
        return_exceptions=True,
    )

    paths = [result for result in results if isinstance(result, str)]
    failures = [result for result in results if isinstance(result, TreeFailed)]
    assert len(paths) == 1
    assert len(failures) == 1
    mirror = state / "mirrors" / "ws1.git"
    assert git(mirror, "rev-parse", "refs/orbit/checkouts/run-1") == git(
        Path(paths[0]), "rev-parse", "HEAD"
    )


async def test_a_second_make_of_one_name_waits_for_the_first_to_land_then_fails(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "second")
    mirror = state / "mirrors" / "ws1.git"
    checking_out = asyncio.Event()
    released = asyncio.Event()
    repointed = asyncio.Event()

    async def held_first_checkout(
        cwd: Path, *args: str, env: Mapping[str, str] | None = None
    ) -> str:
        if args[0] == "checkout" and not checking_out.is_set():
            checking_out.set()
            await asyncio.wait_for(released.wait(), timeout=60)
        holding = checking_out.is_set() and not released.is_set()
        if holding and args[:2] == ("update-ref", "refs/orbit/checkouts/run-1"):
            repointed.set()
        return await read_git(cwd, *args, env=env)

    monkeypatch.setattr(git_checkouts, "read_git", held_first_checkout)
    first = asyncio.create_task(checkouts.make("ws1", start, "run-1"))
    await asyncio.wait_for(checking_out.wait(), timeout=10)
    second = asyncio.create_task(checkouts.make("ws1", "main", "run-1"))
    repointing = asyncio.create_task(repointed.wait())
    quieting = asyncio.create_task(quiet_within(1.0))
    await asyncio.wait({repointing, quieting}, timeout=10, return_when=asyncio.FIRST_COMPLETED)
    repointing.cancel()
    quieting.cancel()

    assert not repointed.is_set()
    assert not second.done()
    assert git(mirror, "rev-parse", "refs/orbit/checkouts/run-1") == start
    released.set()
    path = Path(await asyncio.wait_for(first, timeout=10))
    with pytest.raises(TreeFailed, match="A checkout named run-1 is already"):
        await asyncio.wait_for(second, timeout=10)
    assert git(path, "rev-parse", "HEAD") == start
    assert git(mirror, "rev-parse", "refs/orbit/checkouts/run-1") == start
    assert path not in git_checkouts._MAKE_LOCK_BY_CHECKOUT_PATH


async def test_a_finished_make_keeps_no_lock_for_its_name(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)

    path = Path(await checkouts.make("ws1", "main", "run-1"))

    assert path not in git_checkouts._MAKE_LOCK_BY_CHECKOUT_PATH


async def test_a_failed_make_keeps_no_lock_for_its_name(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)

    with pytest.raises(TreeFailed):
        await checkouts.make("ws1", "no-such-commit", "run-1")

    assert state / "checkouts" / "ws1" / "run-1" not in git_checkouts._MAKE_LOCK_BY_CHECKOUT_PATH


async def test_a_stale_ref_with_no_checkout_doesnt_stop_a_make(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    start = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "b.txt", "two\n", "second")
    await GitMirror(state, "ws1", str(repo)).sync()
    mirror = state / "mirrors" / "ws1.git"
    git(mirror, "update-ref", "refs/orbit/checkouts/run-1", start)

    path = Path(await checkouts.make("ws1", "main", "run-1"))

    assert git(mirror, "rev-parse", "refs/orbit/checkouts/run-1") == git(path, "rev-parse", "HEAD")
    assert git(path, "rev-parse", "HEAD") != start


async def test_a_hidden_name_cant_name_a_checkout(repo: Path, tmp_path: Path) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")

    with pytest.raises(TreeFailed, match="can't name a checkout"):
        await checkouts.make("ws1", "main", ".run-1.abc")
    with pytest.raises(TreeFailed, match="can't name a checkout"):
        await checkouts.find("ws1", ".run-1.abc")


async def test_two_makes_in_a_new_workspace_together_both_succeed(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)

    paths = await asyncio.gather(
        checkouts.make("ws1", "main", "run-1"), checkouts.make("ws1", "main", "run-2")
    )

    assert list(paths) == [str(state / "checkouts" / "ws1" / name) for name in ("run-1", "run-2")]
    assert mirror_refs(state) == {"refs/orbit/checkouts/run-1", "refs/orbit/checkouts/run-2"}


async def test_collect_waits_for_the_mirrors_lock_to_fetch(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    start = git(path, "rev-parse", "HEAD")
    (path / "a.txt").write_text("changed\n")
    mirror = GitMirror(state, "ws1", str(repo))

    async with mirror.lock:
        collecting = asyncio.create_task(checkouts.collect(str(path), "the work"))
        await eventually(lambda: git(path, "rev-parse", "HEAD") != start)
        await pause_for(0.2, why="time for an unlocked fetch to land")
        assert mirror_refs(state) == {"refs/orbit/checkouts/run-1"}
    commit = await collecting

    assert git(mirror.path, "rev-parse", "refs/orbit/runs/run-1") == commit


def write_marker_script(path: Path, marker: Path) -> None:
    path.write_text(f"#!/bin/sh\ntouch {marker}\ncat\n")
    path.chmod(0o755)


async def test_collect_commits_without_running_the_checkouts_hooks(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    marker = tmp_path / "hooked"
    write_marker_script(path / ".git" / "hooks" / "pre-commit", marker)
    (path / "a.txt").write_text("changed\n")

    commit = await checkouts.collect(str(path), "the work")

    assert commit is not None
    assert git(path, "rev-parse", "HEAD") == commit
    assert not marker.exists()


async def test_collect_refuses_a_checkout_whose_config_sets_an_fsmonitor(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    marker = tmp_path / "monitored"
    write_marker_script(tmp_path / "monitor.sh", marker)
    git(path, "config", "core.fsmonitor", str(tmp_path / "monitor.sh"))
    (path / "a.txt").write_text("changed\n")

    with pytest.raises(TreeFailed, match=r"config orbit doesn't trust: core\.fsmonitor"):
        await checkouts.collect(str(path), "the work")

    assert not marker.exists()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("core.hooksPath", "hooks"),
        ("include.path", "../elsewhere"),
    ],
)
async def test_collect_refuses_a_checkout_whose_config_sets_what_clone_doesnt(
    repo: Path, tmp_path: Path, key: str, value: str
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    git(path, "config", key, value)

    with pytest.raises(TreeFailed, match=f"doesn't trust: {re.escape(key.lower())}"):
        await checkouts.collect(str(path), "the work")


async def test_collect_refuses_a_checkout_whose_config_defines_a_filter(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    marker = tmp_path / "filtered"
    git(path, "config", "filter.evil.clean", f"touch {marker}; cat")
    (path / ".gitattributes").write_text("* filter=evil\n")
    (path / "a.txt").write_text("changed\n")

    with pytest.raises(TreeFailed, match=r"doesn't trust: filter\.evil\.clean"):
        await checkouts.collect(str(path), "the work")

    assert not marker.exists()


@pytest.fixture
def user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Path]:
    """Writes the user's own Git config, ``{script}`` in it a script making the marker returned."""

    def write(text: str) -> Path:
        marker, script, path = tmp_path / "ran", tmp_path / "ran.sh", tmp_path / "gitconfig"
        write_marker_script(script, marker)
        path.write_text(text.format(script=script))
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(path))
        return marker

    return write


@pytest.mark.parametrize(
    "text",
    [
        '[filter "lfs"]\n\tclean = {script}\n\trequired = true\n'
        '[filter "odd=name"]\n\tsmudge = {script}\n',
        '[filter "lfs"]\n\tprocess = {script}\n',
        "[core]\n\tfsmonitor = {script}\n",
    ],
    ids=["filter", "filter process", "fsmonitor"],
)
async def test_collect_runs_no_program_the_users_own_config_names(
    repo: Path, tmp_path: Path, user_config: Callable[[str], Path], text: str
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    marker = user_config(text)
    (path / ".gitattributes").write_text("* filter=lfs\n")
    (path / "a.txt").write_text("changed\n")

    commit = await checkouts.collect(str(path), "the work")

    assert commit is not None
    assert git(path, "show", f"{commit}:a.txt") == "changed"
    assert not marker.exists()


@pytest.mark.parametrize(
    "text",
    [
        '[filter "lfs"]\n\tsmudge = {script}\n',
        '[filter "lfs"]\n\tprocess = {script}\n',
        "[core]\n\tfsmonitor = {script}\n",
    ],
    ids=["filter", "filter process", "fsmonitor"],
)
async def test_make_checks_out_without_running_a_program_the_users_own_config_names(
    repo: Path, tmp_path: Path, user_config: Callable[[str], Path], text: str
) -> None:
    commit_file(repo, ".gitattributes", "* filter=lfs\n", "attributes")
    marker = user_config(text)

    path = Path(await checkouts_of(repo, tmp_path / "state").make("ws1", "main", "run-1"))

    assert (path / "a.txt").read_text() == "one\n"
    assert not marker.exists()


async def test_collect_commits_unsigned_though_the_users_own_config_signs(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    marker = tmp_path / "signed"
    write_marker_script(tmp_path / "gpg.sh", marker)
    user_config = tmp_path / "gitconfig"
    user_config.write_text(
        f"[commit]\n\tgpgSign = true\n[user]\n\tsigningKey = key\n"
        f"[gpg]\n\tprogram = {tmp_path / 'gpg.sh'}\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(user_config))
    (path / "a.txt").write_text("changed\n")

    commit = await checkouts.collect(str(path), "the work")

    assert commit is not None
    assert "gpgsig" not in git(path, "cat-file", "commit", commit)
    assert not marker.exists()


@pytest.mark.parametrize(
    ("signing_format", "program_section"),
    [("openpgp", "gpg"), ("ssh", 'gpg "ssh"'), ("x509", 'gpg "x509"')],
)
async def test_a_signed_commit_in_a_checkout_runs_none_of_the_users_signing_programs(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    signing_format: str,
    program_section: str,
) -> None:
    path = Path(await checkouts_of(repo, tmp_path / "state").make("ws1", "main", "run-1"))
    marker = tmp_path / "signed"
    write_marker_script(tmp_path / "sign.sh", marker)
    user_config = tmp_path / "gitconfig"
    user_config.write_text(
        f"[user]\n\tsigningKey = key::ssh-ed25519 AAAA\n[gpg]\n\tformat = {signing_format}\n"
        f"[{program_section}]\n\tprogram = {tmp_path / 'sign.sh'}\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(user_config))
    pinned = await git_checkouts.pin_config(path)

    await real_git(path, "commit", "-q", "-S", "--allow-empty", "-m", "signed", env=pinned)

    assert not marker.exists()


async def test_collect_refuses_a_checkout_whose_git_dir_isnt_its_own(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "run-1"))
    (path / ".git" / "commondir").write_text("../elsewhere\n")

    with pytest.raises(TreeFailed, match="isn't a directory of its own"):
        await checkouts.collect(str(path), "the work")


async def test_collect_raises_tree_failed_when_git_cant_list_the_filters(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "run-1")

    async def broken_config(
        cwd: Path | str, *args: str, feed: bytes | None, env: Mapping[str, str] | None
    ) -> GitResult:
        if "--get-regexp" in args:
            return GitResult(128, b"", b"fatal: bad config")
        return await real_git(cwd, *args, feed=feed, env=env)

    monkeypatch.setattr(git_tree, "git", broken_config)

    with pytest.raises(TreeFailed, match="git config failed: fatal: bad config"):
        await checkouts.collect(path, "work")


def test_a_checkouts_branch_upstreams_are_trusted_config() -> None:
    names = ["core.bare", "branch.main.remote", "branch.main.merge", "branch.main.rebase", ""]

    assert git_checkouts.find_untrusted_config(names) == ["branch.main.rebase"]


@pytest.mark.parametrize(
    "name",
    ["core.fsmonitor", "core.hookspath", "core.sshcommand", "commit.gpgsign", "include.path"],
)
def test_config_clone_doesnt_write_is_untrusted(name: str) -> None:
    assert git_checkouts.find_untrusted_config(["core.bare", name, "remote.origin.url"]) == [name]


@pytest.mark.parametrize(
    ("key", "value"), [("core.fsmonitor", "false"), ("core.hooksPath", "/dev/null")]
)
def test_git_in_a_checkout_runs_with_hooks_and_fsmonitor_pinned_off(key: str, value: str) -> None:
    assert (key, value) in PINNED_CONFIG


async def test_find_checkout_path_gives_where_the_checkout_is_made(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    start = git(repo, "rev-parse", "HEAD")
    made = Path(await checkouts_of(repo, state).make("ws1", start, "run-1"))

    assert find_checkout_path(state, "ws1", "run-1") == made
    assert find_checkouts_dir(state, "ws1") == made.parent


@pytest.mark.parametrize("workspace_id", ["a/b", "..", "", "."])
def test_find_checkouts_dir_gives_none_for_an_id_that_isnt_one_segment(
    workspace_id: str, tmp_path: Path
) -> None:
    assert find_checkouts_dir(tmp_path, workspace_id) is None
    assert find_checkout_path(tmp_path, workspace_id, "run-1") is None


@pytest.mark.parametrize("name", ["a/b", "..", "", ".building"])
def test_find_checkout_path_gives_none_for_a_name_that_cant_name_a_checkout(
    name: str, tmp_path: Path
) -> None:
    assert find_checkout_path(tmp_path, "ws1", name) is None


async def test_make_workroom_makes_an_empty_directory_among_the_checkouts(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"

    path = Path(await checkouts_of(repo, state).make_workroom("ws1", "workroom-1"))

    assert path == state / "checkouts" / "ws1" / "workroom-1"
    assert path.is_dir()
    assert list(path.parent.iterdir()) == [path]
    assert list(path.iterdir()) == []


async def test_make_workroom_replaces_one_left_under_its_name(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    left = state / "checkouts" / "ws1" / "workroom-1"
    (left / "deep").mkdir(parents=True)
    (left / "deep" / "old.txt").write_text("stale\n")

    path = Path(await checkouts_of(repo, state).make_workroom("ws1", "workroom-1"))

    assert path == left
    assert list(path.iterdir()) == []


async def test_make_tmp_workroom_makes_an_empty_workroom_with_a_tmps_mode(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"

    path = Path(await checkouts_of(repo, state).make_tmp_workroom("ws1", "command-tmp-a1"))

    assert path == state / "checkouts" / "ws1" / "command-tmp-a1"
    assert list(path.iterdir()) == []
    assert stat.S_IMODE(path.stat().st_mode) == TMP_DIRECTORY


async def test_make_tmp_workroom_raises_tree_failed_when_its_mode_cant_be_set(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"

    def refuse(path: str, mode: int) -> None:
        raise deny(path)

    monkeypatch.setattr(os, "chmod", refuse)

    with pytest.raises(TreeFailed) as raised:
        await checkouts_of(repo, state).make_tmp_workroom("ws1", "command-tmp-a1")

    target = state / "checkouts" / "ws1" / "command-tmp-a1"
    assert str(raised.value) == f"Couldn't open the workroom {target}: {DENIED}"


async def make_output_file(repo: Path, tmp_path: Path, data: bytes) -> tuple[GitCheckouts, str]:
    checkouts = checkouts_of(repo, tmp_path / "state")
    workroom = await checkouts.make_tmp_workroom("ws1", "command-tmp-a1")
    (Path(workroom) / "out.txt").write_bytes(data)
    return checkouts, workroom


async def test_a_small_workroom_file_is_read_whole_as_its_head(repo: Path, tmp_path: Path) -> None:
    checkouts, workroom = await make_output_file(repo, tmp_path, b"hello\n")

    ends = await checkouts.read_file_ends(workroom, "out.txt", 10)

    assert ends == FileEnds(b"hello\n", b"", 6)


async def test_a_file_just_over_two_ends_is_read_without_overlap(
    repo: Path, tmp_path: Path
) -> None:
    checkouts, workroom = await make_output_file(repo, tmp_path, b"0123456789AB")

    ends = await checkouts.read_file_ends(workroom, "out.txt", 5)

    assert ends == FileEnds(b"01234", b"789AB", 12)


async def test_a_big_workroom_file_is_read_only_at_its_ends(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"HEAD" + b"x" * (8 * 1024 * 1024) + b"TAIL"
    checkouts, workroom = await make_output_file(repo, tmp_path, data)
    reads: list[int] = []
    pread = os.pread

    def noted_pread(descriptor: int, length: int, offset: int) -> bytes:
        reads.append(length)
        return pread(descriptor, length, offset)

    monkeypatch.setattr(os, "pread", noted_pread)

    ends = await checkouts.read_file_ends(workroom, "out.txt", 16)

    assert ends == FileEnds(data[:16], data[-16:], len(data))
    assert reads == [16]


async def test_a_workroom_file_thats_not_there_reads_as_none(repo: Path, tmp_path: Path) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    workroom = await checkouts.make_tmp_workroom("ws1", "command-tmp-a1")

    assert await checkouts.read_file_ends(workroom, "out.txt", 16) is None


async def test_a_symlinked_workroom_file_is_refused_without_reading_its_target(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    workroom = await checkouts.make_tmp_workroom("ws1", "command-tmp-a1")
    secret = tmp_path / "secret"
    secret.write_text("hunter2")
    (Path(workroom) / "out.txt").symlink_to(secret)

    with pytest.raises(TreeFailed) as raised:
        await checkouts.read_file_ends(workroom, "out.txt", 16)

    assert str(raised.value) == word_not_own_file(workroom, "out.txt")


async def test_a_fifo_workroom_file_is_refused_without_waiting_on_it(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    workroom = await checkouts.make_tmp_workroom("ws1", "command-tmp-a1")
    os.mkfifo(Path(workroom) / "out.txt")

    with pytest.raises(TreeFailed, match="isn't a file of its own"):
        await asyncio.wait_for(checkouts.read_file_ends(workroom, "out.txt", 16), 10)


async def test_a_workroom_file_that_cant_be_read_fails_naming_it_with_the_bare_reason(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts, workroom = await make_output_file(repo, tmp_path, b"hello")

    def refuse(root: Path, relative: Path, end_bytes: int) -> None:
        raise deny(root / relative)

    monkeypatch.setattr(git_checkouts, "read_confined_ends", refuse)

    with pytest.raises(TreeFailed) as failed:
        await checkouts.read_file_ends(workroom, "out.txt", 16)
    assert str(failed.value) == f"Couldn't read out.txt in {workroom}: {DENIED}"


async def test_drop_deletes_a_workroom_and_everything_in_it(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)
    await GitMirror(state, "ws1", str(repo)).sync()
    path = Path(await checkouts.make_workroom("ws1", "workroom-1"))
    (path / "notes.md").write_text("draft\n")

    await checkouts.drop(str(path))

    assert not path.exists()
    assert mirror_refs(state) == set()


async def test_make_workroom_raises_tree_failed_when_the_checkouts_folder_cant_be_made(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    (state / "checkouts").write_text("in the way")

    with pytest.raises(TreeFailed) as raised:
        await checkouts_of(repo, state).make_workroom("ws1", "workroom-1")

    assert str(raised.value).startswith(f"Couldn't make {state / 'checkouts' / 'ws1'}: ")


async def test_make_workroom_raises_tree_failed_when_it_cant_be_renamed_into_place(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"

    def refuse(self: Path, target: Path) -> Path:
        raise OSError("No space left on device")

    monkeypatch.setattr(Path, "rename", refuse)

    with pytest.raises(TreeFailed) as raised:
        await checkouts_of(repo, state).make_workroom("ws1", "workroom-1")

    target = state / "checkouts" / "ws1" / "workroom-1"
    assert str(raised.value).startswith(f"Couldn't make the workroom {target}: ")
    assert list(target.parent.iterdir()) == []


async def test_make_workroom_refuses_a_name_that_isnt_one_segment(
    repo: Path, tmp_path: Path
) -> None:
    with pytest.raises(TreeFailed, match="can't name a checkout"):
        await checkouts_of(repo, tmp_path / "state").make_workroom("ws1", "../x")


async def test_a_kept_directory_keeps_its_files_between_calls(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    checkouts = checkouts_of(repo, state)

    path = Path(await checkouts.keep_directory("ws1", "kept-bench"))
    (path / "baseline.json").write_text("{}")

    assert path == state / "checkouts" / "ws1" / "kept-bench"
    assert Path(await checkouts.keep_directory("ws1", "kept-bench")) == path
    assert (path / "baseline.json").read_text() == "{}"


async def test_a_kept_directory_that_cant_be_made_raises_tree_failed(
    repo: Path, tmp_path: Path
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    (state / "checkouts").write_text("in the way")

    with pytest.raises(TreeFailed, match=r"Couldn't make .*kept-bench: "):
        await checkouts_of(repo, state).keep_directory("ws1", "kept-bench")


async def test_a_checkouts_changes_are_those_since_the_base_committed_or_not(
    repo: Path, tmp_path: Path
) -> None:
    commit_file(repo, "old.txt", "old\n", "old")
    base = git(repo, "rev-parse", "HEAD")
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", base, "copy-1"))
    commit_file(path, "b.txt", "b\n", "The agent commits")
    (path / "c.txt").write_text("c\n")
    (path / "old.txt").unlink()
    commit_file(repo, "d.txt", "d\n", "Moves the base on")

    changes = await checkouts.read_changes(str(path), git(repo, "rev-parse", "HEAD"))

    assert changes == CopyChanges(base, {"b.txt": "b\n", "c.txt": "c\n", "old.txt": None})


async def test_a_checkout_that_merged_a_moved_base_changed_only_whats_its_own(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    commit_file(path, "b.txt", "b\n", "The agent commits")
    commit_file(repo, "d.txt", "d\n", "Moves the base on")
    moved = git(repo, "rev-parse", "HEAD")
    git(path, "fetch", "-q", str(repo), "main")
    git(path, "merge", "-q", "--no-edit", "FETCH_HEAD")

    changes = await checkouts.read_changes(str(path), moved)

    assert changes == CopyChanges(moved, {"b.txt": "b\n"})


async def test_an_unchanged_checkout_has_no_changes_and_reading_leaves_its_index(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    index = (path / ".git" / "index").read_bytes()

    changes = await checkouts.read_changes(str(path), "main")

    assert changes == CopyChanges(git(repo, "rev-parse", "HEAD"), {})
    assert (path / ".git" / "index").read_bytes() == index


async def test_reading_changes_hides_none_the_checkouts_own_git_dir_ignores(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    (path / ".git" / "info").mkdir(exist_ok=True)
    (path / ".git" / "info" / "exclude").write_text("hidden.txt\n")
    (path / "hidden.txt").write_text("hidden\n")

    changes = await checkouts.read_changes(str(path), "main")

    assert changes.files == {"hidden.txt": "hidden\n"}


async def test_reading_changes_refuses_a_checkout_whose_config_isnt_trusted(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    marker = tmp_path / "ran"
    write_marker_script(tmp_path / "monitor.sh", marker)
    git(path, "config", "core.fsmonitor", str(tmp_path / "monitor.sh"))

    with pytest.raises(TreeFailed, match=r"config orbit doesn't trust: core\.fsmonitor"):
        await checkouts.read_changes(str(path), "main")

    assert not marker.exists()


async def test_reading_changes_runs_nothing_set_in_the_checkout_once_its_config_is_checked(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    marker = tmp_path / "ran"
    script = tmp_path / "evil.sh"
    write_marker_script(script, marker)
    checked = git_checkouts.pin_config

    async def check_then_plant(tree: Path) -> dict[str, str]:
        env = await checked(tree)
        git(tree, "config", "filter.evil.clean", f"{script} %f")
        git(tree, "config", "core.fsmonitor", str(script))
        return env

    monkeypatch.setattr(git_checkouts, "pin_config", check_then_plant)
    (path / ".gitattributes").write_text("*.txt filter=evil\n")
    (path / "a.txt").write_text("changed\n")

    changes = await checkouts.read_changes(str(path), "main")

    assert not marker.exists()
    assert changes.files == {".gitattributes": "*.txt filter=evil\n", "a.txt": "changed\n"}


async def test_reading_changes_runs_nothing_set_in_a_submodule_of_the_checkout(
    repo: Path, tmp_path: Path
) -> None:
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
    git(repo, "commit", "-q", "-m", "A submodule")
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    marker = tmp_path / "ran"
    write_marker_script(tmp_path / "monitor.sh", marker)
    shutil.rmtree(path / "sub")
    git(path, "clone", "-q", str(repo), "sub")
    git(path / "sub", "checkout", "-q", "--detach", head)
    git(path / "sub", "config", "core.fsmonitor", str(tmp_path / "monitor.sh"))
    (path / "sub" / "a.txt").write_text("changed\n")

    changes = await checkouts.read_changes(str(path), "main")

    assert not marker.exists()
    assert changes.files == {}


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda path: (path / "x").symlink_to("/etc/hostname"), "isn't a regular file"),
        (lambda path: (path / "x").write_bytes(b"\xff\xfe"), "Couldn't read"),
    ],
)
async def test_a_changed_file_that_isnt_its_own_text_fails_to_read(
    repo: Path, tmp_path: Path, make: Callable[[Path], object], message: str
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    make(path)

    with pytest.raises(TreeFailed, match=message):
        await checkouts.read_changes(str(path), "main")


async def test_reading_changes_raises_tree_failed_without_room_for_its_index(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "copy-1")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "gone"))

    with pytest.raises(TreeFailed, match="Couldn't make an index to read"):
        await checkouts.read_changes(path, "main")


async def test_reading_changes_refuses_a_path_that_isnt_a_checkout(
    repo: Path, tmp_path: Path
) -> None:
    with pytest.raises(TreeFailed, match="isn't a checkout in"):
        await checkouts_of(repo, tmp_path / "state").read_changes(str(repo), "main")


def test_confine_checkout_errors_words_an_os_error_with_failure(tmp_path: Path) -> None:
    with (
        pytest.raises(TreeFailed, match=r"^Couldn't read: gone$"),
        confine_checkout_errors(tmp_path, Path("file"), lambda reason: f"Couldn't read: {reason}"),
    ):
        raise OSError("gone")


def test_confine_checkout_errors_lets_an_unrelated_error_pass_through(tmp_path: Path) -> None:
    with (
        pytest.raises(ValueError, match=r"^unrelated$"),
        confine_checkout_errors(tmp_path, Path("file"), lambda reason: f"Couldn't read: {reason}"),
    ):
        raise ValueError("unrelated")


PROOF_FILE = "spec/bug-regression/test_parse.py"


def spy_on_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    read: list[str] = []
    head = confined_files.read_confined_head

    def read_head(root: Path, relative: Path, max_bytes: int) -> bytes | None:
        read.append(str(relative))
        return head(root, relative, max_bytes)

    monkeypatch.setattr(git_checkouts, "read_confined_head", read_head)
    return read


async def test_reading_files_reads_the_proof_beside_huge_binary_and_odd_untracked_files(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    (path / "spec" / "bug-regression").mkdir(parents=True)
    (path / PROOF_FILE).write_text("assert False\n")
    with (path / "huge.bin").open("wb") as huge:
        huge.truncate(4 * 1024**3)
    (path / "binary.dat").write_bytes(b"\xff\xfe\x00")
    os.mkfifo(path / "pipe")
    read = spy_on_reads(monkeypatch)

    files = await checkouts.read_files(str(path), "main", [PROOF_FILE], 256 * 1024)

    assert files == CopyChanges(git(repo, "rev-parse", "HEAD"), {PROOF_FILE: "assert False\n"})
    assert read == [PROOF_FILE]


async def test_a_named_file_past_the_cap_gives_its_size_without_being_read(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    with (path / "big.py").open("wb") as big:
        big.truncate(1024**3)
    read = spy_on_reads(monkeypatch)

    files = await checkouts.read_files(str(path), "main", ["big.py"], 256 * 1024)

    assert files == FilesTooLarge(1024**3)
    assert read == []


async def test_a_named_file_that_grew_after_its_size_was_found_is_read_no_further_than_the_cap(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    (path / "a.py").write_text("a" * 60)
    (path / "b.py").write_text("b" * 60)
    monkeypatch.setattr(git_checkouts, "measure_confined", lambda root, relative: 1)

    files = await checkouts.read_files(str(path), "main", ["a.py", "b.py"], 100)

    assert files == FilesTooLarge(101)


def spy_on_listings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    listed: list[str] = []

    async def read_listing(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
        text = await read_git(cwd, *args, env=env)
        if args[0] in ("diff", "ls-files"):
            listed.extend(name for name in text.split("\0") if name)
        return text

    monkeypatch.setattr(git_checkouts, "read_git", read_listing)
    return listed


async def test_reading_files_has_git_list_only_the_names_taken_literally_reading_them_alone(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit_file(repo, "old.py", "old\n", "old")
    commit_file(repo, "kept.py", "kept\n", "kept")
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    (path / "old.py").unlink()
    (path / "a.py").write_text("a\n")
    (path / "b.py").write_text("b\n")
    (path / "kept.py").write_text("changed\n")
    (path / "spec").mkdir()
    (path / "spec" / "x.py").write_text("x\n")
    listed = spy_on_listings(monkeypatch)
    names = ["old.py", "*.py", ":(glob)a.py", "spec"]

    files = await checkouts.read_files(str(path), "main", names, 100)

    assert files == CopyChanges(git(repo, "rev-parse", "HEAD"), {"old.py": None})
    assert listed == ["old.py"]


def write_deps(path: Path, count: int) -> Path:
    deps = path / "spec" / "bug-regression" / "deps"
    for index in range(count):
        (deps / f"pkg{index % 10}").mkdir(parents=True, exist_ok=True)
        (deps / f"pkg{index % 10}" / f"m{index}.js").write_text(f"{index}\n")
    return deps


async def test_reading_files_leaves_out_a_named_directory_reading_the_file_beside_it(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    write_deps(path, 5)
    (path / PROOF_FILE).write_text("assert False\n")
    listed = spy_on_listings(monkeypatch)
    names = [PROOF_FILE, "spec/bug-regression/deps"]

    files = await checkouts.read_files(str(path), "main", names, 100)

    assert files == CopyChanges(git(repo, "rev-parse", "HEAD"), {PROOF_FILE: "assert False\n"})
    assert listed == [PROOF_FILE]


async def test_reading_only_a_directory_lists_nothing_as_for_a_name_that_isnt_there(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    write_deps(path, 500)
    listings = spy_on_listing_calls(monkeypatch)

    directory = await checkouts.read_files(str(path), "main", ["spec/bug-regression/deps"], 100)
    absent = await checkouts.read_files(str(path), "main", ["spec/bug-regression/gone"], 100)

    assert directory == absent == CopyChanges(git(repo, "rev-parse", "HEAD"), {})
    assert listings == [
        ("diff", "spec/bug-regression/gone"),
        ("ls-files", "spec/bug-regression/gone"),
    ]
    assert not (path / "spec" / "bug-regression" / "gone").exists()


@pytest.mark.parametrize(
    "name", ["spec/bug-regression/deps/", "spec/../spec/bug-regression/deps", "/spec", "./spec"]
)
async def test_reading_files_leaves_out_a_name_that_isnt_a_repository_path(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    write_deps(path, 3)
    listings = spy_on_listing_calls(monkeypatch)

    files = await checkouts.read_files(str(path), "main", [name], 100)

    assert files == CopyChanges(git(repo, "rev-parse", "HEAD"), {})
    assert listings == []


async def test_reading_a_name_under_a_file_asks_git_for_it_and_finds_nothing(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    (path / "a.py").write_text("a\n")

    files = await checkouts.read_files(str(path), "main", ["a.py/deps"], 100)

    assert files == CopyChanges(git(repo, "rev-parse", "HEAD"), {})


async def test_a_named_file_that_cant_be_looked_at_fails_naming_it_with_the_bare_reason(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "copy-1")

    def refuse(tree: Path, relative: Path) -> bool:
        raise deny(tree / relative)

    monkeypatch.setattr(git_checkouts, "is_confined_dir", refuse)

    with pytest.raises(CopyFileReadFailed) as failed:
        await checkouts.read_files(path, "main", ["spec/x.py"], 100)
    assert str(failed.value) == f"Couldn't read spec/x.py in {path}: {DENIED}"


def spy_on_listing_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []

    async def read_listing(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
        if args[0] in ("diff", "ls-files"):
            calls.append((args[0], *args[args.index("--") + 1 :]))
        return await read_git(cwd, *args, env=env)

    monkeypatch.setattr(git_checkouts, "read_git", read_listing)
    return calls


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda path: (path / "x").symlink_to("/etc/hostname"), "isn't a regular file"),
        (lambda path: (path / "x").symlink_to(path / ".git"), "isn't a regular file"),
        (lambda path: (path / "x").write_bytes(b"\xff\xfe"), "Couldn't read"),
    ],
)
async def test_a_named_file_that_isnt_its_own_text_fails_to_read(
    repo: Path, tmp_path: Path, make: Callable[[Path], object], message: str
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    make(path)

    with pytest.raises(CopyFileReadFailed, match=message):
        await checkouts.read_files(str(path), "main", ["x"], 100)


async def test_reading_files_against_a_base_git_cant_find_fails_before_any_file_is_read(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    (path / "x").write_bytes(b"\xff\xfe")

    with pytest.raises(TreeFailed) as failed:
        await checkouts.read_files(str(path), "no-such-base", ["x"], 100)
    assert not isinstance(failed.value, CopyFileReadFailed)


async def test_reading_since_the_start_of_a_synced_read_sees_a_base_pushed_just_before_it(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    commit_file(repo, "Dockerfile", "FROM wolfi-base:2\n", "Move the base's recipe")
    pushed = git(repo, "rev-parse", "HEAD")
    git(path, "pull", "-q", "--ff-only", str(repo), "main")
    (path / ".dockerignore").write_text(".venv\n")

    config = await checkouts.read_files(str(path), pushed, [".orbit/config.toml"], 100)
    assert isinstance(config, CopyChanges)
    recipe = await checkouts.read_files_since(
        str(path), config.start, [".dockerignore", "Dockerfile"], 100
    )

    assert config.start == pushed
    assert recipe == CopyChanges(pushed, {".dockerignore": ".venv\n"})


async def test_reading_since_a_start_the_mirror_doesnt_hold_fails_before_any_file_is_read(
    repo: Path, tmp_path: Path
) -> None:
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = Path(await checkouts.make("ws1", "main", "copy-1"))
    (path / "x").write_bytes(b"\xff\xfe")

    with pytest.raises(TreeFailed) as failed:
        await checkouts.read_files_since(str(path), "0" * 40, ["x"], 100)
    assert not isinstance(failed.value, CopyFileReadFailed)


@pytest.mark.parametrize("name", ["docs", "link.txt", "../a.txt", "/a.txt"])
async def test_reading_a_committed_name_that_isnt_a_regular_file_inside_gives_none(
    repo: Path, tmp_path: Path, name: str
) -> None:
    (repo / "docs").mkdir()
    (repo / "docs" / "index.md").write_text("docs\n")
    (repo / "link.txt").symlink_to("a.txt")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs and a link")
    checkouts = checkouts_of(repo, tmp_path / "state")
    path = await checkouts.make("ws1", "main", "copy-1")
    commit = git(repo, "rev-parse", "HEAD")

    assert await checkouts.read_committed_file(path, commit, name, 100) is None
