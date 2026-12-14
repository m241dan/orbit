"""``orbit db forget``: purging a workspace, as :func:`forget_workspace` does, saying what it
deleted, or why it's refused."""

import asyncio
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orbit.agent import SqliteStore, WorkspaceRegistry
from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL
from orbit.agent.external import workspace_purge
from orbit.agent.external.clone_loss import clone_loss
from orbit.agent.external.moved_dirs import remove_moved_aside
from orbit.agent.external.run_file import RunFile
from orbit.cli import app, backend, maintenance
from tests.agent_fakes import notice
from tests.git_repo import (
    bare_repository,
    commit_file,
    git,
    init_repo,
    rmtree_stopping_partway,
)
from tests.habitat_fakes import FAKE_RUNNER_ID, FakeBuildRuntime, FakeImage
from tests.store_views import record

runner = CliRunner()


async def _used(state: Path, path: Path, sessions: int, *, managed: bool) -> str:
    store = await SqliteStore.open(state)
    try:
        registry = WorkspaceRegistry(store)
        workspace_id = (await registry.find_or_register(str(path))).workspace_id
        if managed:
            await registry.set_managed(workspace_id)
        for number in range(sessions):
            await store.save(workspace_id, record(f"s{number}"))
            await store.append(workspace_id, f"s{number}", [notice(number + 1, f"s{number}", "")])
    finally:
        await store.close()
    return workspace_id


def used(state: Path, path: Path, sessions: int = 1, *, managed: bool = False) -> str:
    """The id of the workspace at ``path``, registered in the store in ``state`` with
    ``sessions`` sessions, each with an event, managed if asked."""
    path.mkdir(parents=True, exist_ok=True)
    return asyncio.run(_used(state, path, sessions, managed=managed))


async def _removed_purging_partway(state: Path, workspace_id: str) -> None:
    store = await SqliteStore.open(state)
    try:
        registry = WorkspaceRegistry(store)
        await registry.set_served(workspace_id, True)
        await registry.set_served(workspace_id, False)
        with pytest.raises(PermissionError):
            await workspace_purge.purge_workspace(store, workspace_id)
    finally:
        await store.close()


def removed_purging_partway(state: Path, workspace_id: str) -> None:
    """Have the workspace ``workspace_id`` in the store in ``state`` flagged served and then
    not, as a server removing it does, then purged as that server purges it, failing partway."""
    asyncio.run(_removed_purging_partway(state, workspace_id))


def registered(state: Path) -> list[str]:
    """The ids of the workspaces registered in the store in ``state``."""
    with closing(sqlite3.connect(state / "orbit.db")) as connection:
        return [str(row[0]) for row in connection.execute("SELECT id FROM workspaces")]


def cloned(tmp_path: Path) -> Path:
    """A clone, with its own git identity, of a bare repository with one commit."""
    clone = tmp_path / "clones" / "proj"
    git(tmp_path, "clone", "-q", str(bare_repository(tmp_path)), str(clone))
    git(clone, "config", "user.name", "Test")
    git(clone, "config", "user.email", "test@example.com")
    return clone


def test_a_workspace_only_local_chats_used_is_purged_keeping_its_directory(
    state: Path, tmp_path: Path
) -> None:
    kept = used(state, tmp_path / "other")
    used(state, tmp_path / "project", 2)
    fallback = state / "fallback"

    result = runner.invoke(app, ["db", "forget", str(tmp_path / "project")])

    assert result.exit_code == 0, result.output
    message = f"Forgot {tmp_path / 'project'}: deleted 2 sessions and 0 fallback files.\n"
    assert result.stdout == message
    assert registered(state) == [kept] and (tmp_path / "project").is_dir()
    assert not fallback.exists() or list(fallback.iterdir()) == []


def test_a_workspace_is_found_by_its_id_and_its_fallback_files_go(
    state: Path, tmp_path: Path
) -> None:
    workspace_id = used(state, tmp_path / "project")
    fallback = state / "fallback" / f"{workspace_id}-s0.jsonl"
    fallback.parent.mkdir(parents=True)
    fallback.write_text("")

    result = runner.invoke(app, ["db", "forget", workspace_id, "--state-dir", str(state)])

    message = f"Forgot {tmp_path / 'project'}: deleted 1 session and 1 fallback file.\n"
    assert result.exit_code == 0 and result.stdout == message
    assert registered(state) == [] and not fallback.exists()


def test_a_workspace_is_forgotten_with_its_uploads(state: Path, tmp_path: Path) -> None:
    used(state, tmp_path / "project")
    uploads = tmp_path / "project" / ".orbit" / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "2026-12-10-spec.md").write_text("spec")

    result = runner.invoke(app, ["db", "forget", str(tmp_path / "project")])

    message = f"Forgot {tmp_path / 'project'}: deleted 1 session, 0 fallback files and 1 upload.\n"
    assert result.exit_code == 0 and result.stdout == message
    assert not uploads.exists()


def test_a_clean_clone_is_purged_with_its_directory(state: Path, tmp_path: Path) -> None:
    clone = cloned(tmp_path)
    used(state, clone, 0, managed=True)

    result = runner.invoke(app, ["db", "forget", str(clone)])

    message = f"Forgot {clone}: deleted 0 sessions, 0 fallback files and its clone {clone}.\n"
    assert result.exit_code == 0 and result.stdout == message
    assert list(clone.parent.iterdir()) == []


def test_a_clone_holding_work_is_refused_listing_it(state: Path, tmp_path: Path) -> None:
    clone = cloned(tmp_path)
    used(state, clone, managed=True)
    commit_file(clone, "b.txt", "new\n", "more")

    result = runner.invoke(app, ["db", "forget", str(clone)])

    assert result.exit_code == 2
    assert result.stderr == (
        f"Can't purge {clone}: deleting its clone would lose 1 commit on main not on its remote.\n"
    )
    assert clone.is_dir()


def test_a_clone_whose_coder_tree_holds_work_is_refused(state: Path, tmp_path: Path) -> None:
    clone = cloned(tmp_path)
    used(state, clone, managed=True)
    coder = clone / ".git" / "orbit" / "coder"
    git(clone, "worktree", "add", "-q", "--detach", str(coder))
    (coder / "b.txt").write_text("new\n")

    result = runner.invoke(app, ["db", "forget", str(clone)])

    assert result.exit_code == 2
    assert result.stderr == (
        f"Can't purge {clone}: deleting its clone would lose uncommitted changes to 1 file.\n"
    )
    assert (coder / "b.txt").is_file()


def test_a_directory_in_a_registered_repository_purges_that_workspace(
    state: Path, tmp_path: Path
) -> None:
    repo = init_repo(tmp_path / "project")
    used(state, repo)
    (repo / "src").mkdir()

    result = runner.invoke(app, ["db", "forget", str(repo / "src")])

    assert result.exit_code == 0, result.output
    assert result.stdout == f"Forgot {repo}: deleted 1 session and 0 fallback files.\n"
    assert registered(state) == []


def test_a_clone_is_checked_for_work_it_would_lose_once(
    state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = cloned(tmp_path)
    used(state, clone, managed=True)
    checked: list[Path] = []

    async def counted(path: Path) -> list[str]:
        checked.append(path)
        return await clone_loss(path)

    monkeypatch.setattr(workspace_purge, "clone_loss", counted)

    result = runner.invoke(app, ["db", "forget", str(clone)])

    assert result.exit_code == 0 and checked == [clone]


def test_a_clone_that_cant_be_deleted_is_forgotten_by_forgetting_it_again(
    state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = cloned(tmp_path)
    workspace_id = used(state, clone, managed=True)

    def refused(path: Path) -> None:
        if path == clone:
            raise PermissionError(f"Permission denied: {path}")
        remove_moved_aside(path)

    with monkeypatch.context() as patched:
        patched.setattr(workspace_purge, "remove_moved_aside", refused)
        failed = runner.invoke(app, ["db", "forget", str(clone)])
    assert (failed.exit_code, failed.stderr) == (2, f"Permission denied: {clone}\n")
    assert registered(state) == [workspace_id] and clone.is_dir()

    result = runner.invoke(app, ["db", "forget", str(clone)])

    message = f"Forgot {clone}: deleted 1 session, 0 fallback files and its clone {clone}.\n"
    assert result.exit_code == 0 and result.stdout == message
    assert registered(state) == [] and not clone.exists()


def test_a_clone_whose_deletion_stops_partway_is_forgotten_by_forgetting_it_again(
    state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = cloned(tmp_path)
    workspace_id = used(state, clone, managed=True)

    with monkeypatch.context() as patched:
        patched.setattr(shutil, "rmtree", rmtree_stopping_partway)
        failed = runner.invoke(app, ["db", "forget", str(clone)])
    assert (failed.exit_code, failed.stderr) == (2, "Permission denied\n")
    assert registered(state) == [workspace_id]

    result = runner.invoke(app, ["db", "forget", str(clone)])

    message = f"Forgot {clone}: deleted 1 session, 0 fallback files and its clone {clone}.\n"
    assert result.exit_code == 0 and result.stdout == message
    assert registered(state) == [] and list(clone.parent.iterdir()) == []


def test_a_clone_a_server_removed_but_couldnt_purge_is_forgotten_while_it_runs(
    state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = cloned(tmp_path)
    workspace_id = used(state, clone, managed=True)
    with monkeypatch.context() as patched:
        patched.setattr(shutil, "rmtree", rmtree_stopping_partway)
        removed_purging_partway(state, workspace_id)
    RunFile(state).write("wss://orbit.example:4567/", os.getpid())
    assert not clone.exists() and (clone.parent / ".proj.purging").is_dir()

    result = runner.invoke(app, ["db", "forget", str(clone)])

    assert result.exit_code == 0, result.output
    # The server's purge deleted the session lock and fallback files before it stopped.
    message = f"Forgot {clone}: deleted 1 session, 0 fallback files and its clone {clone}.\n"
    assert result.stdout == message
    assert registered(state) == [] and list(clone.parent.iterdir()) == []


def test_a_workspace_is_forgotten_with_habitats_on_while_the_runner_is_down(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    used(state, tmp_path / "project")
    config_dir.mkdir()
    runner_url = f"unix://{tmp_path / 'no-runner.sock'}"
    (config_dir / "config.toml").write_text(
        f'[habitats]\nenabled = true\nrunner = "{runner_url}"\n'
    )

    result = runner.invoke(app, ["db", "forget", str(tmp_path / "project")])

    assert result.exit_code == 0, result.output
    assert registered(state) == []


def test_a_workspace_is_forgotten_with_habitats_on_removing_its_images_but_those_in_use(
    state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id = used(state, tmp_path / "project")
    runtime = FakeBuildRuntime()
    monkeypatch.setattr(maintenance, "build_habitat_runtime", lambda _: runtime)
    labels = {RUNNER_LABEL: FAKE_RUNNER_ID, WORKSPACE_LABEL: workspace_id}
    runtime.images["slice"] = FakeImage(labels)
    runtime.images["busy"] = FakeImage(labels, in_use=True)

    result = runner.invoke(app, ["db", "forget", str(tmp_path / "project")])

    assert result.exit_code == 0, result.output
    assert registered(state) == [] and set(runtime.images) == {"busy"}


def test_a_workspace_is_forgotten_with_habitats_off_asking_no_runner(
    state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    used(state, tmp_path / "project")
    asked: list[Path] = []
    monkeypatch.setattr(backend, "RunnerClient", asked.append)

    result = runner.invoke(app, ["db", "forget", str(tmp_path / "project")])

    assert result.exit_code == 0, result.output
    assert registered(state) == [] and asked == []
