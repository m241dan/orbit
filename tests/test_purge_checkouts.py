"""Purging a workspace's mirror and checkouts from orbit's state directory, as ``orbit db forget``
does: deleted with the rest of what orbit keeps of it, before its records, unless the coder's
checkout holds work that hasn't landed; the user's repository untouched."""

from collections.abc import Callable
from pathlib import Path

import pytest

from orbit.agent.domain.purging import PurgeLosses, PurgeRefused
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.agent.external import workspace_purge
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_purge import (
    StorePurging,
    forget_workspace,
    purge_losses,
    purge_workspace,
)
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from tests.git_repo import bare_repository, commit_file, git


@pytest.fixture(autouse=True)
def git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """An identity for commits in checkouts, which a repository's own config doesn't reach."""
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Orbit")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "orbit@example.com")


async def registered(store: SqliteStore, repo: Path) -> str:
    """The id of the workspace at ``repo``, registered in ``store``."""
    return (await WorkspaceRegistry(store).find_or_register(str(repo))).workspace_id


async def coder_checkout(repo: Path, state: Path, workspace_id: str) -> Path:
    """The coder's checkout of ``repo``'s ``main``, on ``orbit/coder``, made in ``state`` from
    the mirror of the workspace ``workspace_id``."""
    checkouts = GitCheckouts(state, lambda key: GitMirror(state, key, str(repo)))
    return Path(await checkouts.make(workspace_id, "main", "coder", branch="orbit/coder"))


async def test_forgetting_deletes_the_mirror_and_a_clean_coder_checkout(
    store: SqliteStore, state: Path, repo: Path
) -> None:
    workspace_id = await registered(store, repo)
    await coder_checkout(repo, state, workspace_id)

    await forget_workspace(store, str(repo))

    assert not (state / "mirrors" / f"{workspace_id}.git").exists()
    assert not (state / "checkouts" / workspace_id).exists()
    assert list((state / "mirrors").iterdir()) == list((state / "checkouts").iterdir()) == []
    assert await WorkspaceRegistry(store).workspace(workspace_id) is None
    assert (repo / "a.txt").is_file()


async def test_a_workspace_with_no_mirror_or_checkouts_is_purged_as_before(
    store: SqliteStore, state: Path, repo: Path
) -> None:
    workspace_id = await registered(store, repo)

    purged = await purge_workspace(store, workspace_id)

    assert (purged.sessions, purged.clone) == (0, None)
    assert not (state / "mirrors").exists() and not (state / "checkouts").exists()


@pytest.mark.parametrize(
    ("change", "loss"),
    [
        (lambda tree: (tree / "a.txt").write_text("x\n"), "uncommitted changes to 1 file"),
        (
            lambda tree: ((tree / "a.txt").write_text("x\n"), git(tree, "stash", "-q")),
            "1 stash",
        ),
        (
            lambda tree: commit_file(tree, "b.txt", "new\n", "more"),
            "1 commit on orbit/coder",
        ),
    ],
)
async def test_a_coder_checkout_holding_unlanded_work_refuses_the_purge_deleting_nothing(
    store: SqliteStore, state: Path, repo: Path, change: Callable[[Path], object], loss: str
) -> None:
    workspace_id = await registered(store, repo)
    checkout = await coder_checkout(repo, state, workspace_id)
    change(checkout)

    with pytest.raises(PurgeRefused) as refusal:
        await forget_workspace(store, workspace_id)

    assert str(refusal.value).startswith(
        f"Can't purge {repo}: deleting its checkouts would lose {loss}"
    )
    assert checkout.is_dir() and (state / "mirrors" / f"{workspace_id}.git").is_dir()
    assert await WorkspaceRegistry(store).workspace(workspace_id) is not None


async def managed_clone(store: SqliteStore, tmp_path: Path) -> tuple[Path, str]:
    """A clone of a bare repository, registered in ``store`` as one orbit made, and its id."""
    clone = tmp_path / "clones" / "proj"
    git(tmp_path, "clone", "-q", str(bare_repository(tmp_path)), str(clone))
    registry = WorkspaceRegistry(store)
    workspace_id = await registered(store, clone)
    await registry.set_managed(workspace_id)
    return clone, workspace_id


@pytest.mark.parametrize(
    ("clone_commit", "expected"),
    [
        ("", "deleting its checkouts would lose 1 stash in the coder's checkout."),
        (
            "b.txt",
            "deleting its clone would lose 1 commit on main not on its remote; deleting its"
            " checkouts would lose 1 stash in the coder's checkout.",
        ),
    ],
)
async def test_a_clone_whose_coder_checkout_holds_work_is_refused_naming_each_part_holding_it(
    store: SqliteStore, state: Path, tmp_path: Path, clone_commit: str, expected: str
) -> None:
    clone, workspace_id = await managed_clone(store, tmp_path)
    if clone_commit:
        commit_file(clone, clone_commit, "new\n", "more")
    checkout = await coder_checkout(clone, state, workspace_id)
    (checkout / "a.txt").write_text("x\n")
    git(checkout, "stash", "-q")

    with pytest.raises(PurgeRefused) as refusal:
        await forget_workspace(store, workspace_id)

    assert str(refusal.value) == f"Can't purge {clone}: {expected}"
    assert clone.is_dir() and checkout.is_dir()
    assert (state / "mirrors" / f"{workspace_id}.git").is_dir()
    assert await WorkspaceRegistry(store).workspace(workspace_id) is not None


async def test_checkouts_that_cant_be_deleted_leave_it_registered_for_a_second_purge(
    store: SqliteStore, state: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id = await registered(store, repo)
    await coder_checkout(repo, state, workspace_id)
    checkouts = state / "checkouts" / workspace_id
    removing = workspace_purge._remove_moved_aside

    def refused(directory: Path) -> None:
        if directory == checkouts:
            raise PermissionError(f"Can't delete {directory}")
        removing(directory)

    with monkeypatch.context() as patched:
        patched.setattr(workspace_purge, "_remove_moved_aside", refused)
        with pytest.raises(PermissionError):
            await forget_workspace(store, workspace_id)
    assert await WorkspaceRegistry(store).workspace(workspace_id) is not None
    assert checkouts.is_dir() and (state / "mirrors" / f"{workspace_id}.git").is_dir()

    await forget_workspace(store, workspace_id)

    assert not checkouts.exists() and not (state / "mirrors" / f"{workspace_id}.git").exists()
    assert await WorkspaceRegistry(store).workspace(workspace_id) is None


async def test_a_mirror_whose_deletion_stops_partway_is_deleted_by_a_second_purge(
    store: SqliteStore, state: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id = await registered(store, repo)
    await coder_checkout(repo, state, workspace_id)
    mirror = state / "mirrors" / f"{workspace_id}.git"
    removing = workspace_purge._remove_tree

    def refused(directory: Path) -> None:
        if directory.name.endswith(".git.purging") and directory.exists():
            raise PermissionError(f"Can't delete {directory}")
        removing(directory)

    with monkeypatch.context() as patched:
        patched.setattr(workspace_purge, "_remove_tree", refused)
        with pytest.raises(PermissionError):
            await purge_workspace(store, workspace_id)
    assert await WorkspaceRegistry(store).workspace(workspace_id) is not None
    assert not mirror.exists()

    await purge_workspace(store, workspace_id)

    assert not mirror.exists() and list((state / "mirrors").iterdir()) == []
    assert list((state / "checkouts").iterdir()) == []
    assert await WorkspaceRegistry(store).workspace(workspace_id) is None


async def test_an_id_that_isnt_one_path_segment_names_no_mirror_or_checkouts(
    store: SqliteStore, state: Path, repo: Path
) -> None:
    outside = state / "outside"
    (outside / "coder").mkdir(parents=True)
    workspace = RegisteredWorkspace("../outside", str(repo), served=False, managed=False)
    purging = StorePurging(store)

    losses = await purge_losses(workspace, state)
    await purging.remove_checkouts(workspace.id)
    await purging.remove_mirror(workspace.id)

    assert losses == PurgeLosses()
    assert (outside / "coder").is_dir()
