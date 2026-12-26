import shutil
from pathlib import Path

import pytest

from orbit.agent.external.identity_homes import find_conversations_dir
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_purge import StorePurging, purge_workspace
from orbit.agent.external.workspace_registry import WorkspaceRegistry

pytestmark = pytest.mark.usefixtures("git_identity")

KEPT_FILES = (
    "claude/.credentials.json",
    "claude/projects/-work/old.jsonl",
    "kiro/kiro-cli-db/data.sqlite3",
    "kiro/sessions/old.json",
    "kiro/session-index/old.json",
    "conversations/other/coder/claude/projects/-work/b.jsonl",
)


def agent_home(state: Path) -> Path:
    return state / "homes" / "orbit-agent"


def write_files(root: Path, names: tuple[str, ...]) -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(f"made up {name}\n".encode())


def read_files(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


async def registered(store: SqliteStore, repo: Path) -> str:
    return (await WorkspaceRegistry(store).find_or_register(str(repo))).workspace_id


async def test_purging_deletes_its_conversations_and_leaves_the_login_old_folders_and_others(
    store: SqliteStore, state: Path, repo: Path
) -> None:
    workspace_id = await registered(store, repo)
    home = agent_home(state)
    write_files(home, KEPT_FILES)
    before = read_files(home)
    write_files(
        home / "conversations" / workspace_id,
        ("planner/claude/projects/-work/a.jsonl", "planner/kiro/sessions/a.json"),
    )

    await purge_workspace(store, workspace_id)

    assert not (home / "conversations" / workspace_id).exists()
    assert read_files(home) == before
    assert sorted(path.name for path in (home / "conversations").iterdir()) == ["other"]
    assert await WorkspaceRegistry(store).workspace(workspace_id) is None


async def test_a_workspace_with_no_conversations_is_purged(
    store: SqliteStore, state: Path, repo: Path
) -> None:
    workspace_id = await registered(store, repo)

    await purge_workspace(store, workspace_id)

    assert not agent_home(state).exists()
    assert await WorkspaceRegistry(store).workspace(workspace_id) is None


def test_a_workspace_id_of_one_path_segment_names_its_conversations(state: Path) -> None:
    assert find_conversations_dir(state, "w1") == agent_home(state) / "conversations" / "w1"


@pytest.mark.parametrize("workspace_id", ["..", "a/b", "", "."])
def test_a_workspace_id_that_isnt_one_path_segment_names_no_conversations(
    state: Path, workspace_id: str
) -> None:
    assert find_conversations_dir(state, workspace_id) is None


@pytest.mark.parametrize("workspace_id", ["..", "a/b", ""])
async def test_a_workspace_id_that_isnt_one_path_segment_deletes_no_conversations(
    store: SqliteStore, state: Path, workspace_id: str
) -> None:
    home = agent_home(state)
    write_files(home, (*KEPT_FILES, "conversations/a/b/coder/claude/c.jsonl"))
    before = read_files(home)

    await StorePurging(store).remove_conversations(workspace_id)

    assert read_files(home) == before


async def test_conversations_whose_deletion_stops_partway_are_deleted_by_a_second_purge(
    store: SqliteStore, state: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id = await registered(store, repo)
    home = agent_home(state)
    write_files(home, KEPT_FILES)
    before = read_files(home)
    write_files(home / "conversations" / workspace_id, ("coder/claude/a.jsonl",))
    removing = shutil.rmtree

    def refused(directory: Path) -> None:
        if directory.name == f".{workspace_id}.purging":
            raise PermissionError(f"Can't delete {directory}")
        removing(directory)

    with monkeypatch.context() as patched:
        patched.setattr(shutil, "rmtree", refused)
        with pytest.raises(PermissionError):
            await purge_workspace(store, workspace_id)
    assert await WorkspaceRegistry(store).workspace(workspace_id) is not None

    await purge_workspace(store, workspace_id)

    assert sorted(path.name for path in (home / "conversations").iterdir()) == ["other"]
    assert read_files(home) == before
    assert await WorkspaceRegistry(store).workspace(workspace_id) is None
