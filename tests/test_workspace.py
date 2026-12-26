import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.trees import GitFailed
from orbit.agent.external import workspace
from orbit.agent.external.git import GitResult
from orbit.agent.external.git import git as run_git
from orbit.agent.external.workspace import (
    list_changed_paths,
    read_tree_bundle,
    write_workspace_tree,
)
from orbit.protocol import Event, TaskSpec, VerificationSkipped
from tests.agent_fakes import STEP, Steps
from tests.git_repo import commit_file, git, init_repo


@pytest.fixture
def staged(tmp_path: Path) -> Path:
    root = init_repo(tmp_path / "staged")
    (root / ".gitignore").write_text("ignored/\n")
    (root / "tracked.py").write_text("x = 1\n")
    git(root, "add", ".")
    return root


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "scratch"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    return directory


def index_of(root: Path) -> Path:
    return root / git(root, "rev-parse", "--git-path", "index")


async def test_an_unchanged_tree_has_the_same_id(staged: Path) -> None:
    first = await write_workspace_tree(staged)
    assert isinstance(first, str)
    assert await write_workspace_tree(staged) == first


async def test_touching_a_file_keeps_the_id(staged: Path) -> None:
    before = await write_workspace_tree(staged)
    stat = (staged / "tracked.py").stat()
    os.utime(staged / "tracked.py", ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert await write_workspace_tree(staged) == before


async def test_rewriting_a_file_with_the_same_content_keeps_the_id(staged: Path) -> None:
    before = await write_workspace_tree(staged)
    (staged / "tracked.py").unlink()
    (staged / "tracked.py").write_text("x = 1\n")
    assert await write_workspace_tree(staged) == before


async def test_changing_a_byte_changes_the_id(staged: Path) -> None:
    before = await write_workspace_tree(staged)
    (staged / "tracked.py").write_text("x = 2\n")
    assert await write_workspace_tree(staged) != before


async def test_making_a_tracked_file_executable_changes_the_id(staged: Path) -> None:
    before = await write_workspace_tree(staged)
    (staged / "tracked.py").chmod(0o755)
    assert await write_workspace_tree(staged) != before


async def test_adding_an_untracked_file_changes_the_id(staged: Path) -> None:
    before = await write_workspace_tree(staged)
    (staged / "new.py").write_text("")
    assert await write_workspace_tree(staged) != before


async def test_deleting_a_tracked_file_changes_the_id(staged: Path) -> None:
    before = await write_workspace_tree(staged)
    (staged / "tracked.py").unlink()
    assert await write_workspace_tree(staged) != before


async def test_ignored_files_do_not_count(staged: Path) -> None:
    before = await write_workspace_tree(staged)
    (staged / "ignored").mkdir()
    (staged / "ignored" / "cache.bin").write_text("noise")
    assert await write_workspace_tree(staged) == before


async def test_the_real_index_is_left_as_it_was(staged: Path, scratch: Path) -> None:
    (staged / "tracked.py").write_text("x = 2\n")
    (staged / "new.py").write_text("")
    index = index_of(staged)
    content, mtime = index.read_bytes(), index.stat().st_mtime_ns
    cached = git(staged, "diff", "--cached", "--name-status")

    assert isinstance(await write_workspace_tree(staged), str)

    assert (index.read_bytes(), index.stat().st_mtime_ns) == (content, mtime)
    assert git(staged, "diff", "--cached", "--name-status") == cached
    assert list(scratch.iterdir()) == []


def record_copies(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The sources of the index copies made from now on, recorded as the real copy runs."""
    sources: list[Path] = []
    real_copy = shutil.copy2

    def recording_copy(source: Path, target: Path) -> object:
        sources.append(Path(source))
        return real_copy(source, target)

    monkeypatch.setattr(shutil, "copy2", recording_copy)
    return sources


async def test_a_racily_clean_rewrite_of_the_same_size_changes_the_id(staged: Path) -> None:
    git(staged, "config", "core.trustctime", "false")
    recorded = (staged / "tracked.py").stat().st_mtime_ns - 10_000_000_000
    os.utime(staged / "tracked.py", ns=(recorded, recorded))
    git(staged, "add", "tracked.py")
    before = await write_workspace_tree(staged)
    (staged / "tracked.py").write_text("x = 2\n")
    os.utime(staged / "tracked.py", ns=(recorded, recorded))
    os.utime(index_of(staged), ns=(recorded, recorded))
    assert await write_workspace_tree(staged) != before


async def test_the_index_is_copied_with_its_timestamps(
    staged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied: list[int] = []
    real_add = run_git

    async def noting_git(
        cwd: Path | str, *args: str, stderr: bool = True, env: Mapping[str, str] | None = None
    ) -> GitResult:
        if args[0] == "add" and env is not None:
            copied.append(Path(env["GIT_INDEX_FILE"]).stat().st_mtime_ns)
        return await real_add(cwd, *args, stderr=stderr, env=env)

    monkeypatch.setattr(workspace, "git", noting_git)
    assert isinstance(await write_workspace_tree(staged), str)
    assert copied == [index_of(staged).stat().st_mtime_ns]


async def test_the_index_copied_is_the_repositorys_own(
    staged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = record_copies(monkeypatch)
    assert isinstance(await write_workspace_tree(staged), str)
    assert [source.resolve() for source in sources] == [(staged / ".git" / "index").resolve()]


async def test_from_a_linked_worktree_its_own_index_is_copied(
    staged: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit_file(staged, "tracked.py", "x = 1\n", "start")
    linked = tmp_path / "linked"
    git(staged, "worktree", "add", "-q", "--detach", str(linked))
    sources = record_copies(monkeypatch)
    assert isinstance(await write_workspace_tree(linked), str)
    own = staged / ".git" / "worktrees" / "linked" / "index"
    assert own.exists()
    assert [source.resolve() for source in sources] == [own.resolve()]


async def test_a_repository_without_an_index_is_told_and_keeps_none(
    tmp_path: Path, scratch: Path
) -> None:
    root = init_repo(tmp_path / "empty")
    (root / "a.py").write_text("")
    assert isinstance(await write_workspace_tree(root), str)
    assert not index_of(root).exists()
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("failing", ["add", "write-tree"])
async def test_when_git_fails_the_id_says_so_and_nothing_is_left_behind(
    failing: str, staged: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing_git(
        cwd: Path | str, *args: str, stderr: bool = True, env: Mapping[str, str] | None = None
    ) -> GitResult:
        if args[0] == failing:
            return GitResult(128, b"", b"fatal: broken")
        return await run_git(cwd, *args, stderr=stderr, env=env)

    monkeypatch.setattr(workspace, "git", failing_git)
    assert await write_workspace_tree(staged) == GitFailed()
    assert list(scratch.iterdir()) == []


async def test_an_unreadable_index_says_git_failed(
    staged: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(source: Path, target: Path) -> None:
        raise PermissionError(source)

    monkeypatch.setattr(shutil, "copy2", refuse)
    assert await write_workspace_tree(staged) == GitFailed()
    assert list(scratch.iterdir()) == []


async def test_outside_a_git_work_tree_the_id_says_git_failed(tmp_path: Path) -> None:
    assert await write_workspace_tree(tmp_path) == GitFailed()


async def test_without_git_the_id_says_git_failed(
    staged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "")
    assert await write_workspace_tree(staged) == GitFailed()


async def test_a_task_that_rewrote_a_file_unchanged_skips_verification(staged: Path) -> None:
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    tasks = Tasks(TaskBoard(), publish)
    task = TaskSpec(prompt="Tidy tracked.py.")
    task_id = tasks.board.add(task)
    steps = Steps()
    verification = Verification(steps, write_workspace_tree)
    verifier = Verifier(verification, lambda: (STEP,), tasks, publish)

    before = await verifier.state_before(task, str(staged))
    (staged / "tracked.py").write_text("x = 1\n")

    assert await verifier.check(task_id, before, str(staged)) is None
    assert VerificationSkipped(task_id=task_id, reason="no_changes") in published
    assert steps.runs == []


async def test_the_changed_paths_list_a_modified_an_added_and_a_deleted_file(
    staged: Path,
) -> None:
    (staged / "gone.py").write_text("")
    before = await write_workspace_tree(staged)
    (staged / "tracked.py").write_text("x = 2\n")
    (staged / "docs").mkdir()
    (staged / "docs" / "new.md").write_text("new\n")
    (staged / "gone.py").unlink()
    after = await write_workspace_tree(staged)
    assert isinstance(before, str) and isinstance(after, str)

    changed = await list_changed_paths(staged, before, after)

    assert isinstance(changed, list)
    assert sorted(changed) == ["docs/new.md", "gone.py", "tracked.py"]


async def test_the_changed_paths_of_an_unknown_tree_say_git_failed(staged: Path) -> None:
    after = await write_workspace_tree(staged)
    assert isinstance(after, str)
    assert await list_changed_paths(staged, "0" * 40, after) == GitFailed()


async def test_without_git_the_changed_paths_say_git_failed(
    staged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = await write_workspace_tree(staged)
    assert isinstance(tree, str)
    monkeypatch.setenv("PATH", "")
    assert await list_changed_paths(staged, tree, tree) == GitFailed()


async def test_the_bundle_is_read_from_the_written_tree_including_unstaged_files(
    staged: Path,
) -> None:
    (staged / "docs" / "area").mkdir(parents=True)
    (staged / "docs" / "index.md").write_text("# Docs\n")
    (staged / "docs" / "area" / "x.md").write_text("# X\n")
    (staged / "docs" / "notes.txt").write_text("not the bundle\n")
    tree = await write_workspace_tree(staged)
    assert isinstance(tree, str)
    assert await read_tree_bundle(staged, tree) == {
        "docs/area/x.md": "# X",
        "docs/index.md": "# Docs",
    }


async def test_reading_the_bundle_of_a_tree_git_lacks_fails(staged: Path) -> None:
    with pytest.raises(TreeFailed, match="git ls-tree failed"):
        await read_tree_bundle(staged, "0" * 40)
