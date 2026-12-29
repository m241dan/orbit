import asyncio
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.application.workspace_source import WorkspaceUnavailable
from orbit.agent.domain.config import OrbitConfig
from orbit.agent.external.cloner import Cloner
from orbit.agent.external.served_workspaces import (
    Configuring,
    Restored,
    ServedWorkspace,
    ServedWorkspaces,
)
from orbit.agent.external.sqlite_schema import StoreError
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.store_startup import OpenedStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import INTERNAL
from tests.git_repo import init_repo
from tests.store_views import database


def build_no_host(
    workspace: ServedWorkspace, config: OrbitConfig
) -> Callable[[OpenedStore], WorkspaceHost]:

    def build(opened: OpenedStore) -> WorkspaceHost:
        raise AssertionError(f"No host of {workspace.root} is built.")

    return build


@pytest.fixture
def opened(state: Path) -> Iterator[SqliteStore]:
    """The store is opened and closed outside any event loop, as a server's is."""
    store = asyncio.run(SqliteStore.open(state))
    yield store
    asyncio.run(store.close())


def make_workspaces(store: SqliteStore, tmp_path: Path) -> ServedWorkspaces:
    configuring = Configuring(tmp_path / "config", worktree=False)
    return ServedWorkspaces(
        store, build_no_host, Cloner(tmp_path / "clones"), configuring=configuring
    )


@pytest.fixture
def source(opened: SqliteStore, tmp_path: Path) -> Iterator[ServedWorkspaces]:
    """The workspaces' locks are let go after the test."""
    served = make_workspaces(opened, tmp_path)
    yield served
    served.let_go()


def make_directories(tmp_path: Path, *names: str) -> list[Path]:
    return [init_repo(tmp_path / name) for name in names]


def flag_earlier(store: SqliteStore, tmp_path: Path, *roots: Path) -> None:
    earlier = make_workspaces(store, tmp_path)
    for root in roots:
        earlier.served(root)
    earlier.flag_served()
    earlier.let_go()


def list_roots(restored: Restored) -> list[Path]:
    return [workspace.root for workspace, _ in restored.served]


def test_a_workspace_flagged_before_is_served_again(
    opened: SqliteStore, source: ServedWorkspaces, tmp_path: Path
) -> None:
    [root] = make_directories(tmp_path, "earlier")
    flag_earlier(opened, tmp_path, root)

    restored = source.flag_and_restore()

    assert list_roots(restored) == [root] and restored.warnings == ()
    assert len(source.locks) == 1


def test_a_workspace_flagged_before_whose_directory_is_gone_is_skipped_with_a_warning(
    opened: SqliteStore, source: ServedWorkspaces, tmp_path: Path
) -> None:
    fine, gone = make_directories(tmp_path, "fine", "gone")
    flag_earlier(opened, tmp_path, fine, gone)
    shutil.rmtree(gone)

    restored = source.flag_and_restore()

    assert list_roots(restored) == [fine]
    assert restored.warnings == (f"The workspace {gone} is gone, so it isn't served.",)


def test_a_workspace_flagged_before_that_cant_be_served_is_skipped_with_a_warning(
    opened: SqliteStore, source: ServedWorkspaces, tmp_path: Path
) -> None:
    broken, fine = make_directories(tmp_path, "broken", "fine")
    flag_earlier(opened, tmp_path, broken, fine)
    (broken / ".orbit").mkdir(exist_ok=True)
    (broken / ".orbit" / "config.toml").write_text("not = [toml\n")

    restored = source.flag_and_restore()

    assert list_roots(restored) == [fine]
    [warning] = restored.warnings
    assert warning.startswith(f"The workspace {broken} isn't served: Invalid orbit configuration")


@pytest.mark.usefixtures("no_git_identity")
def test_a_workspace_flagged_before_that_git_has_no_identity_for_is_skipped_with_a_warning(
    opened: SqliteStore, tmp_path: Path
) -> None:
    anonymous, fine = make_directories(tmp_path, "anonymous", "fine")
    flag_earlier(opened, tmp_path, anonymous, fine)
    subprocess.run(["git", "config", "--unset", "user.email"], cwd=anonymous, check=True)
    configuring = Configuring(tmp_path / "config", worktree=True)
    source = ServedWorkspaces(
        opened, build_no_host, Cloner(tmp_path / "clones"), configuring=configuring
    )

    restored = source.flag_and_restore()
    source.let_go()

    assert list_roots(restored) == [fine]
    [warning] = restored.warnings
    assert warning.startswith(f"The workspace {anonymous} isn't served: Git has no identity")


def test_a_workspace_flagged_before_thats_no_repository_now_is_skipped_saying_how_to_drop_it(
    opened: SqliteStore, source: ServedWorkspaces, tmp_path: Path
) -> None:
    plain, fine = make_directories(tmp_path, "plain", "fine")
    flag_earlier(opened, tmp_path, plain, fine)
    shutil.rmtree(plain / ".git")

    restored = source.flag_and_restore()

    assert list_roots(restored) == [fine]
    assert restored.warnings == (
        f"The workspace {plain} isn't served: {plain} isn't a git repository, and Orbit runs"
        " agents only in git repositories; run git init there. Or run orbit db forget"
        f" {plain} to drop its records.",
    )
    assert list(plain.iterdir()) == []


def test_a_workspace_flagged_before_and_added_again_is_served_once(
    opened: SqliteStore, source: ServedWorkspaces, tmp_path: Path
) -> None:
    [root] = make_directories(tmp_path, "added")
    flag_earlier(opened, tmp_path, root)
    source.served(root)

    restored = source.flag_and_restore()

    assert restored.served == () and restored.warnings == ()
    assert len(source.locks) == 1


def test_the_workspace_added_stays_the_latest_added_over_those_flagged_before(
    opened: SqliteStore, source: ServedWorkspaces, tmp_path: Path
) -> None:
    added, earlier = make_directories(tmp_path, "added", "earlier")
    flag_earlier(opened, tmp_path, earlier)
    source.served(added)

    source.flag_and_restore()

    assert asyncio.run(source.latest_added()) == str(added)


def test_a_store_failing_as_the_flags_are_read_leaves_every_flag_as_it_was(
    opened: SqliteStore,
    source: ServedWorkspaces,
    state: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added, earlier = make_directories(tmp_path, "added", "earlier")
    flag_earlier(opened, tmp_path, earlier)
    source.served(added)

    async def gone(self: WorkspaceRegistry) -> list[tuple[str, str]]:
        raise StoreError("The store is gone.")

    monkeypatch.setattr(WorkspaceRegistry, "served", gone)

    with pytest.raises(WorkspaceUnavailable, match=r"^The store is gone\.$") as failure:
        source.flag_and_restore()

    assert failure.value.code == INTERNAL
    with database(state) as connection:
        rows = connection.execute("SELECT path, served FROM workspaces ORDER BY path").fetchall()
    assert rows == [(str(added), 0), (str(earlier), 1)]
